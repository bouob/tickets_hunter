#!/usr/bin/env python3
#encoding=utf-8
"""platforms/famiticket.py -- FamiTicket platform (famiticket.com.tw)."""

import asyncio
import json
import random
import re
import time

import util
from nodriver_common import (
    CONST_FROM_TOP_TO_BOTTOM,
    CONST_MAXBOT_ANSWER_ONLINE_FILE,
    is_page_reload_enabled,
    play_sound_while_ordering,
    send_discord_notification,
    send_telegram_notification,
    sleep_with_pause_check,
)


__all__ = [
    "nodriver_fami_login",
    "nodriver_fami_activity",
    "fami_check_queue_status",
    "nodriver_fami_verify",
    "fami_pick_ticket_row",
    "fami_filter_excluded_rows",
    "fami_filter_short_areas",
    "nodriver_fami_date_auto_select",
    "nodriver_fami_area_auto_select",
    "nodriver_fami_date_to_area",
    "nodriver_fami_ticket_agree",
    "nodriver_fami_ticket_select",
    "nodriver_fami_home_auto_select",
    "nodriver_famiticket_main",
]

_state = {}

# Activity page dialogs (Bootstrap 4 modals, shown = "show" class):
# - #queueModal: busy queue. The page calls ToGetWaiting() again by itself when
#   its 10 s countdown ends; clicking buy restarts that countdown and closing
#   the dialog cancels it, so the bot only waits.
# - #verifyModal: buy question, shown when ToBuy answers STATUS 1. A wrong
#   answer keeps it open and shows #alertModal with CONST_FAMI_WRONG_ANSWER_TEXT.
# - #verifyPrefModal: offer verification. A wrong answer writes #prefResult.
# The question inputs are always in the page, hidden, so presence means nothing.
CONST_FAMI_QUESTION_FIELDS = {
    "buy": {"modal": "#verifyModal", "input": "#verifyAnswer",
            "button": "#btnVerifyAnswer", "error": "#alertText"},
    "pref": {"modal": "#verifyPrefModal", "input": "#verifyPrefAnswer",
             "button": "#btnVerifyPrefAnswer", "error": "#prefResult"},
}
CONST_FAMI_WRONG_ANSWER_TEXT = "答案不正確"
CONST_FAMI_LOG_INTERVAL = 10
CONST_FAMI_VERIFY_WAIT_MAX = 3.0
CONST_FAMI_POLL_INTERVAL = 0.2
# Sales is an SPA: after 確認選購 the URL stays /Sales/Home/Index/{guid} and
# the page shows 票券資訊確認中 for ~1 s (live 2026-11-23) before the cart
# (.purchase-detail) appears. Until then the ticket step is still on screen, so
# the next loop must not submit again. Same URL + time guard as FunOne.
CONST_FAMI_SUBMIT_COOLDOWN = 5.0
# After 我要購票 the page needs a moment to show a dialog or go to /Sales/;
# clicking again on every loop pass meanwhile restarts the site's flow.
CONST_FAMI_BUY_CLICK_COOLDOWN = 2.0
# Tries of one answer whose result could not be read before giving up on it
CONST_FAMI_VERIFY_UNKNOWN_MAX = 3
# Floor for the /Home -> homepage redirect, same 3 s as the other platforms
CONST_FAMI_MIN_REDIRECT_INTERVAL = 3
# User-facing (shown without verbose): only the user can fix the setting
CONST_FAMI_SALES_HOMEPAGE_REMINDER = (
    "[FamiTicket] 首頁網址填的是購票頁（/Sales/Home/Index/...），這個網址只在按「我要購票」後有效，"
    "直接開會被導回首頁。請把首頁網址改成活動頁（/Home/Activity/Info/...）。")


def _fami_activity_state_js() -> str:
    """Script that reads which activity page dialog is shown."""
    return '''
        (() => {
            const shown = (sel) => {
                const el = document.querySelector(sel);
                return !!el && el.classList.contains('show');
            };
            const text = (sel) => {
                const el = document.querySelector(sel);
                return el ? el.innerText.trim() : '';
            };
            const btn = document.querySelector('#buyWaiting');
            return {
                buy: shown('#verifyModal'),
                pref: shown('#verifyPrefModal'),
                queue: shown('#queueModal'),
                queueText: text('#queueText'),
                alert: shown('#alertModal') ? text('#alertText') : '',
                canBuy: !!btn && !btn.disabled,
            };
        })()
    '''


def fami_is_submit_cooldown(url, submitted_url, submitted_time, now):
    """True while the submit issued for `url` is still in flight.

    Bounded by both URL and time: it releases when the page moves on, and
    expires on its own if the submit failed, so it can never latch.
    """
    if not submitted_url or submitted_url != url:
        return False
    return (now - submitted_time) < CONST_FAMI_SUBMIT_COOLDOWN


def _fami_log_throttled(key, message, debug):
    """Log a repeating wait message at most once per CONST_FAMI_LOG_INTERVAL."""
    now = time.time()
    if now - _state.get(key, 0) >= CONST_FAMI_LOG_INTERVAL:
        _state[key] = now
        debug.log(message)


async def _fami_redirect_home_throttled(tab, homepage, config_dict, debug):
    """Go back to the event page from /Home, at most once per reload interval.

    Same guard as tixcraft / funone / ibon: without it a homepage that bounces
    back to /Home is reopened on every loop pass.
    """
    interval = config_dict.get("advanced", {}).get("auto_reload_page_interval", 0)
    interval = max(interval or 0, CONST_FAMI_MIN_REDIRECT_INTERVAL)
    now = time.time()
    if now - _state.get("last_homepage_redirect_time", 0) <= interval:
        return False
    _state["last_homepage_redirect_time"] = now
    debug.log(f"[FAMITICKET MAIN] Redirecting to activity: {homepage[:60]}...")
    try:
        await tab.get(homepage)
    except Exception as exc:
        debug.log(f"[FAMITICKET MAIN] Redirect failed: {exc}")
        return False
    return True


async def _fami_read_activity_state(tab, debug):
    try:
        page_state = await tab.evaluate(_fami_activity_state_js())
    except Exception as exc:
        debug.log(f"[FAMI ACTIVITY] Error reading page state: {exc}")
        return None
    return page_state if isinstance(page_state, dict) else None


async def nodriver_fami_login(tab, config_dict):
    """
    FamiTicket login
    """
    debug = util.create_debug_logger(config_dict)

    fami_account = config_dict["accounts"]["fami_account"].strip()
    fami_password = config_dict["accounts"]["fami_password"].strip()

    if len(fami_account) < 4:
        debug.log("[FAMI LOGIN] Account is empty or too short")
        return False

    if len(fami_password) == 0:
        debug.log("[FAMI LOGIN] Password is empty")
        return False

    debug.log(f"[FAMI LOGIN] Attempting login with account: {fami_account[:3]}***")

    is_login_success = False

    try:
        await asyncio.sleep(random.uniform(0.8, 1.2))

        original_url = tab.url if hasattr(tab, 'url') else str(tab.target.url)

        inputed_text = await tab.evaluate('document.querySelector("#usr_act").value')
        if not inputed_text or len(inputed_text) == 0:
            account_elem = await tab.query_selector('#usr_act')
            if account_elem:
                await account_elem.click()
                await asyncio.sleep(random.uniform(0.1, 0.2))
                await account_elem.send_keys(fami_account)
                debug.log("[FAMI LOGIN] Account filled")
                await asyncio.sleep(random.uniform(0.3, 0.5))
        elif inputed_text == fami_account:
            debug.log("[FAMI LOGIN] Account already correct")
        else:
            debug.log(f"[FAMI LOGIN] Account has different value: {inputed_text[:10]}...")

        inputed_pwd = await tab.evaluate('document.querySelector("#usr_pwd").value')
        if not inputed_pwd or len(inputed_pwd) == 0:
            password_elem = await tab.query_selector('#usr_pwd')
            if password_elem:
                await password_elem.click()
                await asyncio.sleep(random.uniform(0.1, 0.2))
                await password_elem.send_keys(fami_password)
                debug.log(f"[FAMI LOGIN] Password filled (length: {len(fami_password)})")
                await asyncio.sleep(random.uniform(0.3, 0.5))

                actual_pwd = await tab.evaluate('document.querySelector("#usr_pwd").value')
                debug.log(f"[FAMI LOGIN] Actual password length in field: {len(actual_pwd) if actual_pwd else 0}")
        else:
            debug.log("[FAMI LOGIN] Password already filled")

        login_btn = await tab.query_selector('button#btnLogin')
        if login_btn:
            await login_btn.click()
            debug.log("[FAMI LOGIN] Login button clicked, waiting for URL change...")

            for _ in range(20):
                await asyncio.sleep(0.5)
                current_url = tab.url if hasattr(tab, 'url') else str(tab.target.url)
                if current_url != original_url:
                    is_login_success = True
                    debug.log(f"[FAMI LOGIN] URL changed to: {current_url[:50]}...")
                    break
            else:
                debug.log("[FAMI LOGIN] URL did not change after 10 seconds")

    except Exception as exc:
        debug.log(f"[FAMI LOGIN] Error: {str(exc)}")

    return is_login_success

async def nodriver_fami_activity(tab, config_dict):
    """Stage 3: activity page - click buy unless a dialog is already handling it.

    Returns:
        bool: True when the buy button was clicked
    """
    debug = util.create_debug_logger(config_dict)

    page_state = await _fami_read_activity_state(tab, debug)
    if page_state is None:
        return False

    # Stage 7 dialogs are answered by nodriver_fami_verify
    if page_state.get("buy") or page_state.get("pref"):
        return False

    if fami_check_queue_status(page_state, debug):
        return False

    if page_state.get("alert"):
        _fami_log_throttled("alert_log_time",
                            f"[FAMI ACTIVITY] Alert shown: {page_state['alert']}", debug)

    if not page_state.get("canBuy"):
        return False

    if time.time() - _state.get("buy_click_time", 0) < CONST_FAMI_BUY_CLICK_COOLDOWN:
        _fami_log_throttled("buy_wait_log_time",
                            "[FAMI ACTIVITY] Buy clicked, waiting for the page to respond", debug)
        return False

    try:
        clicked = await tab.evaluate('''
            (() => {
                const btn = document.querySelector('#buyWaiting');
                if (btn && !btn.disabled) {
                    btn.click();
                    return true;
                }
                return false;
            })()
        ''')
    except Exception as exc:
        debug.log(f"[FAMI ACTIVITY] Error: {exc}")
        return False

    if clicked is True:
        _state["buy_click_time"] = time.time()
        debug.log("[FAMI ACTIVITY] Buy button clicked (#buyWaiting)")
        return True
    return False


def fami_check_queue_status(page_state, debug) -> bool:
    """Stage 11: True while the busy queue dialog is shown (the bot only waits)."""
    if not page_state.get("queue"):
        return False
    queue_text = " ".join(page_state.get("queueText", "").split())
    _fami_log_throttled("queue_log_time", f"[FAMI QUEUE] Waiting in queue: {queue_text}", debug)
    return True


def _fami_submit_answer_js(fields, answer) -> str:
    """Script that fills the answer and clicks the dialog's own submit button."""
    return '''
        (() => {
            const input = document.querySelector(%s);
            const btn = document.querySelector(%s);
            if (!input || !btn || btn.disabled) return false;
            input.value = %s;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            btn.click();
            return true;
        })()
    ''' % (json.dumps(fields["input"]), json.dumps(fields["button"]), json.dumps(answer))


def _fami_answer_result_js(fields) -> str:
    """Script that reads the dialog after an answer: still pending, or error text."""
    return '''
        (() => {
            const btn = document.querySelector(%s);
            const modal = document.querySelector(%s);
            const error = document.querySelector(%s);
            const alertModal = document.querySelector('#alertModal');
            const errorShown = %s === '#alertText'
                ? !!alertModal && alertModal.classList.contains('show')
                : true;
            return {
                pending: !!btn && btn.disabled,
                open: !!modal && modal.classList.contains('show'),
                error: errorShown && error ? error.innerText.trim() : '',
            };
        })()
    ''' % (json.dumps(fields["button"]), json.dumps(fields["modal"]),
           json.dumps(fields["error"]), json.dumps(fields["error"]))


def _fami_answer_outcome(kind, result) -> str:
    """'accepted' once the dialog closed, 'wrong' for the site's wrong-answer
    message, 'unknown' while it is still open with no or other text."""
    if not result.get("open"):
        return "accepted"
    error = result.get("error", "")
    if kind == "buy":
        return "wrong" if CONST_FAMI_WRONG_ANSWER_TEXT in error else "unknown"
    return "wrong" if error else "unknown"


async def _fami_wait_answer_result(tab, config_dict, fields):
    """Poll until the site answers (submit button enabled again).

    Returns:
        dict or None: the dialog state, None when paused, timed out or the page left
    """
    script = _fami_answer_result_js(fields)
    deadline = time.time() + CONST_FAMI_VERIFY_WAIT_MAX
    while time.time() < deadline:
        if await sleep_with_pause_check(tab, CONST_FAMI_POLL_INTERVAL, config_dict):
            return None
        try:
            result = await tab.evaluate(script)
        except Exception:
            return None
        if isinstance(result, dict) and not result.get("pending"):
            return result
    return None


async def _fami_dismiss_alert(tab):
    """Close a leftover alert (e.g. the last wrong answer) with its own button."""
    await tab.evaluate('''
        (() => {
            const modal = document.querySelector('#alertModal');
            if (!modal || !modal.classList.contains('show')) return false;
            const btn = modal.querySelector('[data-dismiss="modal"]');
            if (btn) btn.click();
            return !!btn;
        })()
    ''')


async def nodriver_fami_verify(tab, config_dict, fail_list=None):
    """Stage 7: answer the buy question or offer verification dialog when shown.

    Answers come from user_guess_string; a wrong one goes into fail_list.

    Returns:
        tuple: (is_verify_success, fail_list); success is True when no dialog is shown
    """
    if fail_list is None:
        fail_list = []
    debug = util.create_debug_logger(config_dict)

    page_state = await _fami_read_activity_state(tab, debug)
    if page_state is None:
        return False, fail_list
    kind = "buy" if page_state.get("buy") else "pref" if page_state.get("pref") else None
    if kind is None:
        _state.pop("verify_unknown", None)
        return True, fail_list
    fields = CONST_FAMI_QUESTION_FIELDS[kind]

    answer_list = util.get_answer_list_from_user_guess_string(config_dict, CONST_MAXBOT_ANSWER_ONLINE_FILE)
    answer = next((a for a in answer_list if a not in fail_list), "")
    if not answer:
        _fami_log_throttled("verify_log_time",
                            f"[FAMI VERIFY] Question shown ({kind}), no answer left to try", debug)
        return False, fail_list

    try:
        await _fami_dismiss_alert(tab)
        submitted = await tab.evaluate(_fami_submit_answer_js(fields, answer))
    except Exception as exc:
        debug.log(f"[FAMI VERIFY] Error: {exc}")
        return False, fail_list
    if submitted is not True:
        return False, fail_list

    # Answers can be member codes or serials: log the position, not the value
    answer_tag = f"#{answer_list.index(answer) + 1} ({len(answer)} chars)"
    debug.log(f"[FAMI VERIFY] Answer {answer_tag} submitted ({kind})")
    result = await _fami_wait_answer_result(tab, config_dict, fields)
    if result is None:
        return False, fail_list
    outcome = _fami_answer_outcome(kind, result)
    unknown = _state.setdefault("verify_unknown", {})
    if outcome == "unknown":
        # Not proof of success: the next pass reads the dialog again and may
        # retry, but one answer is given up after CONST_FAMI_VERIFY_UNKNOWN_MAX
        unknown[answer] = unknown.get(answer, 0) + 1
        debug.log(f"[FAMI VERIFY] Answer {answer_tag} result unclear "
                  f"({unknown[answer]}/{CONST_FAMI_VERIFY_UNKNOWN_MAX})")
        if unknown[answer] < CONST_FAMI_VERIFY_UNKNOWN_MAX:
            return False, fail_list
    unknown.pop(answer, None)
    if outcome != "accepted":
        fail_list.append(answer)
        debug.log(f"[FAMI VERIFY] Answer {answer_tag} failed, fail_list size: {len(fail_list)}")
        return False, fail_list

    debug.log("[FAMI VERIFY] Answer accepted")
    return True, fail_list

def _fami_ticket_rows_js() -> str:
    """Script that lists ticket type rows: text and the counts each select offers."""
    return r'''
        (() => [...document.querySelectorAll('.ticket')].map((row, idx) => {
            const select = row.querySelector('select');
            return {
                idx: idx,
                text: (row.innerText || '').trim().replace(/\s+/g, ' '),
                values: select ? [...select.options].map((o) => o.value).filter((v) => v !== '') : [],
            };
        }))()
    '''


def _fami_set_ticket_count_js(row_idx, ticket_number) -> str:
    """Script that picks ticket_number in one row's select (React reads the change event)."""
    return '''
        (() => {
            const row = document.querySelectorAll('.ticket')[%d];
            const select = row ? row.querySelector('select') : null;
            if (!select) return false;
            const i = [...select.options].findIndex((o) => o.value === %s);
            if (i < 0) return false;
            select.selectedIndex = i;
            select.dispatchEvent(new Event('change', { bubbles: true }));
            return true;
        })()
    ''' % (int(row_idx), json.dumps(str(ticket_number)))


def _fami_is_excluded_text(config_dict, text):
    """True when text matches keyword_exclude.

    util.is_row_match_keyword counts an empty row as a match, which would drop
    a row whose text has not rendered yet; a blank row is never excluded here.
    """
    if not config_dict.get("keyword_exclude", ""):
        return False
    if not util.format_keyword_string(text):
        return False
    return util.reset_row_text_if_match_keyword_exclude(config_dict, text)


def fami_pick_ticket_row(rows, config_dict, ticket_number, debug):
    """Stage 6: first ticket type row that offers ticket_number and is not excluded.

    The page lists several ticket types (全票, 優待票, 身障票, 套票 ...) and the
    first one is not always the plain ticket. A bundle row offers only its own
    size (e.g. 3 for 戰友三人同行), so a row without ticket_number is skipped
    instead of buying a different count.

    Returns:
        int or None: row index, None when no row fits
    """
    wanted = str(ticket_number)
    for row in rows:
        text = row.get("text", "")
        if _fami_is_excluded_text(config_dict, text):
            debug.log(f"[FAMI TICKET] Excluded by keyword_exclude: {text[:40]}")
            continue
        if wanted not in row.get("values", []):
            debug.log(f"[FAMI TICKET] No {wanted} on row: {text[:40]}")
            continue
        return row.get("idx")
    debug.log(f"[FAMI TICKET] No ticket type offers {wanted} ticket(s)")
    return None


CONST_FAMI_AREA_REMAIN_PATTERN = re.compile(r"剩餘\s*(\d+)")


def fami_filter_excluded_rows(rows, config_dict, debug, tag):
    """Stage 4/5: drop date or area rows whose text matches the exclude keywords."""
    if not config_dict.get("keyword_exclude", ""):
        return rows
    kept = []
    for row in rows:
        text = row.get("txt", row.get("text", ""))
        if _fami_is_excluded_text(config_dict, text):
            debug.log(f"[{tag}] Excluded by keyword_exclude: {text[:50]}")
        else:
            kept.append(row)
    return kept


def fami_filter_short_areas(areas, ticket_number, debug):
    """Stage 5: drop areas showing fewer seats left (剩餘 N) than ticket_number.

    Areas marked 熱賣中 show no count and are kept.
    """
    kept = []
    for area in areas:
        text = area.get("txt", area.get("text", ""))
        match = CONST_FAMI_AREA_REMAIN_PATTERN.search(text)
        if match and int(match.group(1)) < ticket_number:
            debug.log(f"[FAMI AREA] Only {match.group(1)} left, need {ticket_number}: {text[:40]}")
            continue
        kept.append(area)
    return kept


async def nodriver_fami_date_auto_select(tab, config_dict, last_activity_url):
    """
    FamiTicket date auto selection
    """
    debug = util.create_debug_logger(config_dict)

    auto_select_mode = config_dict["date_auto_select"].get("mode", CONST_FROM_TOP_TO_BOTTOM)
    date_keyword = config_dict["date_auto_select"].get("date_keyword", "").strip()
    date_auto_fallback = config_dict.get('date_auto_fallback', False)
    auto_reload_coming_soon_page_enable = config_dict["tixcraft"].get("auto_reload_coming_soon_page", False)

    # The date list swaps to the area step by AJAX ~1 s after 立即購買, on the
    # same URL (live 2026-11-25: 18 clicks in that second). Same guard as submit.
    current_url = tab.url if hasattr(tab, 'url') else str(tab.target.url)
    if fami_is_submit_cooldown(current_url, _state.get("date_click_url", ""),
                               _state.get("date_click_time", 0), time.time()):
        _fami_log_throttled("date_wait_log_time",
                            "[FAMI DATE] Date clicked, waiting for the area step", debug)
        return False

    if _state.get("date_config_logged_url") != current_url:
        _state["date_config_logged_url"] = current_url
        debug.log(f"[FAMI DATE] date_keyword: {date_keyword}")
        debug.log(f"[FAMI DATE] auto_select_mode: {auto_select_mode}")
        debug.log(f"[FAMI DATE] date_auto_fallback: {date_auto_fallback}")

    is_date_selected = False
    matched_rows = []

    try:
        formated_area_list_result = await tab.evaluate('''
            (function() {
                var rows = document.querySelectorAll('.session__list > tbody > tr');
                var result = [];
                for (var i = 0; i < rows.length; i++) {
                    var row = rows[i];
                    var html = row.innerHTML || "";
                    var text = row.innerText || "";
                    if (html.indexOf('<button') !== -1 && html.indexOf('\u7acb\u5373\u8cfc\u8cb7') !== -1) {
                        result.push({
                            idx: i,
                            txt: text
                        });
                    }
                }
                return JSON.stringify(result);
            })()
        ''')

        formated_area_list = []
        if formated_area_list_result:
            if isinstance(formated_area_list_result, str):
                formated_area_list = json.loads(formated_area_list_result)
            elif isinstance(formated_area_list_result, list):
                formated_area_list = formated_area_list_result

        row_count = len(formated_area_list)
        debug.log(f"[FAMI DATE] Found {row_count} date rows with buy button")
        formated_area_list = fami_filter_excluded_rows(formated_area_list, config_dict, debug, "FAMI DATE")
        if row_count > 0 and not formated_area_list:
            # Dates are on sale but all excluded: not the coming-soon empty list,
            # so do not reload the page for it
            _fami_log_throttled("date_excluded_log_time",
                                f"[FAMI DATE] All {row_count} date rows excluded by keyword_exclude", debug)
            return False

        if len(formated_area_list) > 0:
            if len(date_keyword) == 0:
                matched_rows = formated_area_list
            else:
                keywords = util.parse_keyword_string_to_array(date_keyword)
                if not keywords:
                    keywords = [kw.strip() for kw in date_keyword.split(',') if kw.strip()]
                for item in formated_area_list:
                    item_text = item.get('txt', item.get('text', ''))
                    row_text = util.format_keyword_string(item_text)
                    for keyword in keywords:
                        formatted_keyword = util.format_keyword_string(keyword)
                        if formatted_keyword in row_text:
                            matched_rows.append(item)
                            debug.log(f"[FAMI DATE KEYWORD] Matched keyword '{keyword}' in: {item_text[:50]}...")
                            break

                debug.log(f"[FAMI DATE] Matched dates: {len(matched_rows)}")

        if len(matched_rows) == 0 and len(formated_area_list) > 0:
            if date_auto_fallback:
                debug.log("[DATE FALLBACK] date_auto_fallback=true, triggering auto fallback")
                matched_rows = formated_area_list
            else:
                debug.log("[DATE FALLBACK] date_auto_fallback=false, fallback is disabled")
                return False

        target_item = util.get_target_item_from_matched_list(matched_rows, auto_select_mode)

        if target_item:
            try:
                target_index = target_item.get('idx', target_item.get('index', 0))
                target_text = target_item.get('txt', target_item.get('text', ''))
                click_result = await tab.evaluate(f'''
                    (function() {{
                        var rows = document.querySelectorAll('.session__list > tbody > tr');
                        if (rows[{target_index}]) {{
                            var btn = rows[{target_index}].querySelector('button');
                            if (btn) {{
                                btn.click();
                                return true;
                            }}
                        }}
                        return false;
                    }})()
                ''')

                if click_result:
                    is_date_selected = True
                    _state["date_click_url"] = current_url
                    _state["date_click_time"] = time.time()
                    debug.log(f"[FAMI DATE SELECT] Selected date: {target_text[:50]}...")
                else:
                    debug.log("[FAMI DATE] Button not found in target row")
            except Exception as click_exc:
                debug.log(f"[FAMI DATE] Click error: {str(click_exc)}")

        if len(formated_area_list) == 0:
            await asyncio.sleep(0.5)

            page_type = await tab.evaluate('''
                (function() {
                    if (document.querySelector('.ticket__title')) return 'ticket';
                    if (document.querySelector('.purchase-detail')) return 'cart';
                    return 'date';
                })()
            ''')

            if page_type == 'ticket':
                debug.log("[FAMI DATE] No date rows, but found ticket selection page - delegating")
                return await nodriver_fami_ticket_select(tab, config_dict)

            if page_type == 'cart':
                debug.log("[FAMI DATE] No date rows, but found cart page - clicking next")
                next_result = await tab.evaluate('''
                    (function() {
                        var btn = document.querySelector('.purchase-detail__next');
                        if (btn && !btn.disabled) {
                            btn.click();
                            return true;
                        }
                        return false;
                    })()
                ''')
                return next_result

            if auto_reload_coming_soon_page_enable and is_page_reload_enabled(config_dict, debug, "FAMI DATE"):
                debug.log("[FAMI DATE] Date list is empty, triggering auto-reload")

                auto_reload_page_interval = util.get_reload_interval(config_dict)
                if auto_reload_page_interval > 0:
                    await asyncio.sleep(auto_reload_page_interval)

                if last_activity_url:
                    await tab.get(last_activity_url)
                    await asyncio.sleep(0.3)

    except Exception as exc:
        debug.log(f"[FAMI DATE] Error: {str(exc)}")

    return is_date_selected

async def nodriver_fami_area_auto_select(tab, config_dict, area_keyword_item):
    """
    FamiTicket area auto selection
    """
    debug = util.create_debug_logger(config_dict)

    auto_select_mode = config_dict["area_auto_select"].get("mode", CONST_FROM_TOP_TO_BOTTOM)
    area_auto_fallback = config_dict.get('area_auto_fallback', False)

    debug.log(f"[FAMI AREA] area_keyword_item: {area_keyword_item}")
    debug.log(f"[FAMI AREA] auto_select_mode: {auto_select_mode}")
    debug.log(f"[FAMI AREA] area_auto_fallback: {area_auto_fallback}")

    is_area_selected = False
    is_need_refresh = False
    matched_areas = []

    wait_time = random.uniform(0.4, 0.8)
    await tab.sleep(wait_time)

    try:
        formated_area_list_result = await tab.evaluate('''
            (function() {
                var areas = document.querySelectorAll('div > a.area');
                var result = [];
                for (var i = 0; i < areas.length; i++) {
                    var area = areas[i];
                    var html = area.outerHTML || "";
                    var text = area.innerText || "";
                    if (text.indexOf('\u552e\u5b8c') !== -1) continue;
                    if (html.indexOf('"area disabled"') !== -1) continue;
                    if (area.classList.contains('disabled')) continue;
                    if (text.length > 0) {
                        result.push({
                            idx: i,
                            txt: text
                        });
                    }
                }
                return JSON.stringify(result);
            })()
        ''')

        formated_area_list = []
        if formated_area_list_result:
            if isinstance(formated_area_list_result, str):
                formated_area_list = json.loads(formated_area_list_result)
            elif isinstance(formated_area_list_result, list):
                formated_area_list = formated_area_list_result

        debug.log(f"[FAMI AREA] Found {len(formated_area_list)} available areas")
        formated_area_list = fami_filter_excluded_rows(formated_area_list, config_dict, debug, "FAMI AREA")
        formated_area_list = fami_filter_short_areas(
            formated_area_list, config_dict.get("ticket_number", 2), debug)

        if len(formated_area_list) > 0:
            if len(area_keyword_item) == 0:
                matched_areas = formated_area_list
            else:
                keywords = [kw.strip() for kw in area_keyword_item.split(' ') if kw.strip()]

                for item in formated_area_list:
                    item_text = item.get('txt', item.get('text', ''))
                    row_text = util.format_keyword_string(item_text)
                    is_match = True

                    for keyword in keywords:
                        formatted_keyword = util.format_keyword_string(keyword)
                        if formatted_keyword not in row_text:
                            is_match = False
                            break

                    if is_match:
                        matched_areas.append(item)
                        debug.log(f"[FAMI AREA KEYWORD] AND logic matched: {keywords} in: {item_text[:50]}...")

                        if auto_select_mode == CONST_FROM_TOP_TO_BOTTOM:
                            break

                debug.log(f"[FAMI AREA] Matched areas: {len(matched_areas)}")

        if len(matched_areas) == 0 and len(formated_area_list) > 0:
            if area_auto_fallback:
                debug.log("[AREA FALLBACK] area_auto_fallback=true, triggering auto fallback")
                matched_areas = formated_area_list
            else:
                debug.log("[AREA FALLBACK] area_auto_fallback=false, fallback is disabled")
                return True, False

        target_item = util.get_target_item_from_matched_list(matched_areas, auto_select_mode)

        if target_item:
            try:
                target_index = target_item.get('idx', target_item.get('index', 0))
                target_text = target_item.get('txt', target_item.get('text', ''))
                click_result = await tab.evaluate(f'''
                    (function() {{
                        var areas = document.querySelectorAll('div > a.area');
                        if (areas[{target_index}]) {{
                            areas[{target_index}].click();
                            return true;
                        }}
                        return false;
                    }})()
                ''')

                if click_result:
                    is_area_selected = True
                    debug.log(f"[FAMI AREA SELECT] Selected area: {target_text[:50]}...")
                else:
                    debug.log("[FAMI AREA] Area element not found")
            except Exception as click_exc:
                debug.log(f"[FAMI AREA] Click error: {str(click_exc)}")

        if len(matched_areas) == 0:
            is_need_refresh = True
            debug.log("[FAMI AREA] No matched areas, need refresh")

    except Exception as exc:
        debug.log(f"[FAMI AREA] Error: {str(exc)}")

    return is_need_refresh, is_area_selected

async def nodriver_fami_date_to_area(tab, config_dict, last_activity_url):
    """
    FamiTicket area selection coordinator: tries each area keyword group in turn via nodriver_fami_area_auto_select
    """
    debug = util.create_debug_logger(config_dict)

    debug.log("[FAMI DATE TO AREA] Starting date to area flow")

    area_keyword = config_dict["area_auto_select"].get("area_keyword", "").strip()
    area_keyword_and = config_dict["area_auto_select"].get("area_keyword_and", [])

    area_keyword = util.format_keyword_for_display(area_keyword)

    keyword_groups = []

    if isinstance(area_keyword_and, list) and len(area_keyword_and) > 0:
        for group in area_keyword_and:
            if isinstance(group, list) and len(group) > 0:
                keyword_groups.append(' '.join(group))

    if len(keyword_groups) == 0 and len(area_keyword) > 0:
        delimiter = util.CONST_KEYWORD_DELIMITER if util.CONST_KEYWORD_DELIMITER in area_keyword else ','
        for kw in area_keyword.split(delimiter):
            if kw.strip():
                keyword_groups.append(kw.strip())

    if len(keyword_groups) == 0:
        keyword_groups.append("")

    debug.log(f"[FAMI DATE TO AREA] ========================================")
    debug.log(f"[FAMI DATE TO AREA] Raw area_keyword: '{area_keyword}'")
    debug.log(f"[FAMI DATE TO AREA] Raw area_keyword_and: {area_keyword_and}")
    debug.log(f"[FAMI DATE TO AREA] Parsed keyword_groups: {keyword_groups}")
    debug.log(f"[FAMI DATE TO AREA] Total groups to try: {len(keyword_groups)}")
    debug.log(f"[FAMI DATE TO AREA] ========================================")

    is_area_selected = False

    for keyword_item in keyword_groups:
        debug.log(f"[FAMI DATE TO AREA] Trying keyword group: '{keyword_item}'")

        is_need_refresh, is_area_selected = await nodriver_fami_area_auto_select(
            tab, config_dict, keyword_item
        )

        if is_area_selected:
            break

    return is_area_selected

async def nodriver_fami_ticket_agree(tab, config_dict):
    """Stage 9: tick the terms checkboxes on the Sales ticket page.

    Both .ts-note__check boxes are required: the site's React form
    (/Sales/Scripts/bundle.js) refuses 確認選購 with "請勾選已詳細閱讀並同意相關
    條款及契約。" unless the vendor terms (personal data for the organiser) and
    the member terms / sales contract are both ticked. A real click fires the
    React onChange; setting .checked would not update its state.

    Returns:
        int: number of checkboxes ticked by this call
    """
    debug = util.create_debug_logger(config_dict)
    try:
        ticked = await tab.evaluate('''
            (() => {
                let count = 0;
                document.querySelectorAll('.ts-note__check').forEach((cb) => {
                    if (!cb.checked) {
                        cb.click();
                        count++;
                    }
                });
                return count;
            })()
        ''')
    except Exception as exc:
        debug.log(f"[FAMI AGREE] Error: {exc}")
        return 0
    ticked = ticked if isinstance(ticked, int) else 0
    debug.log(f"[FAMI AGREE] Ticked {ticked} terms checkbox(es)")
    return ticked


def _fami_notify_no_ticket_type(config_dict, url, ticket_number, debug):
    """Tell the user once per ticket page that no ticket type fits.

    The bot does not buy a different count on its own, so the user has to
    change 票數 / 排除關鍵字 or pick a ticket type by hand.
    """
    if _state.get("no_ticket_type_url") == url:
        return
    _state["no_ticket_type_url"] = url
    debug.log(f"[FAMI TICKET] No ticket type offers {ticket_number} ticket(s) "
              "(or all are excluded); not buying a different count - pick one by hand")
    if config_dict.get("advanced", {}).get("play_sound", {}).get("ticket", True):
        play_sound_while_ordering(config_dict)


async def nodriver_fami_ticket_select(tab, config_dict):
    """
    FamiTicket ticket selection page handling
    """
    debug = util.create_debug_logger(config_dict)

    current_url = tab.url if hasattr(tab, 'url') else str(tab.target.url)
    if fami_is_submit_cooldown(current_url, _state.get("submit_url", ""),
                               _state.get("submit_time", 0), time.time()):
        _fami_log_throttled("submit_wait_log_time",
                            "[FAMI TICKET] Submitted, waiting for the cart", debug)
        return False

    debug.log("[FAMI TICKET] Processing ticket selection page")

    result = False

    try:
        title_text = await tab.evaluate('document.querySelector(".ticket__title")?.innerText || ""')
        if not title_text:
            debug.log("[FAMI TICKET] Not a ticket selection page (no .ticket__title)")
            return False
        debug.log(f"[FAMI TICKET] Found ticket: {title_text}")

        ticket_number = config_dict.get("ticket_number", 2)
        debug.log(f"[FAMI TICKET] Selecting ticket number: {ticket_number}")

        rows = await tab.evaluate(_fami_ticket_rows_js())
        rows = rows if isinstance(rows, list) else []
        target_idx = fami_pick_ticket_row(rows, config_dict, ticket_number, debug)
        if target_idx is None:
            # No rows yet is a blank render, not a reason to alert the user
            if rows:
                _fami_notify_no_ticket_type(config_dict, current_url, ticket_number, debug)
            return False

        select_result = await tab.evaluate(_fami_set_ticket_count_js(target_idx, ticket_number))
        if select_result is not True:
            debug.log(f"[FAMI TICKET] Could not set {ticket_number} on ticket row {target_idx}")
            return False
        debug.log(f"[FAMI TICKET] Ticket number {ticket_number} selected on row {target_idx}")

        await asyncio.sleep(0.3)

        await nodriver_fami_ticket_agree(tab, config_dict)

        await asyncio.sleep(0.3)

        submit_result = await tab.evaluate('''
            (function() {
                var btn = document.querySelector('.ts-opts__auto');
                if (btn && !btn.classList.contains('disabled')) {
                    btn.click();
                    return true;
                }
                return false;
            })()
        ''')

        if submit_result:
            debug.log("[FAMI TICKET] Submit button clicked")
            result = True
            # Return to the main loop at once; the cooldown stops a resubmit
            # until the cart shows (page type "cart") or the time runs out.
            _state["submit_url"] = current_url
            _state["submit_time"] = time.time()
        else:
            debug.log("[FAMI TICKET] Submit button not available or disabled")

    except Exception as exc:
        debug.log(f"[FAMI TICKET] Error: {str(exc)}")

    return result

async def nodriver_fami_home_auto_select(tab, config_dict, last_activity_url):
    """
    FamiTicket home page entry handling (URL routing)
    """
    debug = util.create_debug_logger(config_dict)

    page_type = await tab.evaluate('''
        (function() {
            if (document.querySelector('.purchase-detail')) return 'cart';
            if (document.querySelector('.ticket__title')) return 'ticket';
            if (document.querySelector('.area-list') ||
                document.querySelector('.area-selector__title')) return 'area';
            return 'date';
        })()
    ''')

    # Called every loop pass; log the step once when it changes (FunOne /
    # FANSI GO last_page_type), not 5 lines per pass while the cart loads.
    is_new_page_type = _state.get("last_page_type") != page_type
    _state["last_page_type"] = page_type

    if debug.enabled and is_new_page_type:
        debug.log("[FAMI HOME] Processing home/sales page")
        debug.log(f"[FAMI HOME DEBUG] Page type detected: '{page_type}'")
        debug_selectors = await tab.evaluate('''
            (function() {
                return {
                    cart: !!document.querySelector('.purchase-detail'),
                    ticket: !!document.querySelector('.ticket__title'),
                    area_list: !!document.querySelector('.area-list'),
                    area_selector: !!document.querySelector('.area-selector__title')
                };
            })()
        ''')
        debug.log(f"[FAMI HOME DEBUG] Selector check: {debug_selectors}")
        debug.log(f"[FAMI HOME DEBUG] area_auto_select.enable: {config_dict['area_auto_select'].get('enable', True)}")

    # 1. Cart page
    if page_type == 'cart':
        if is_new_page_type:
            debug.log("[FAMI HOME] Detected cart/order page")
        next_result = await tab.evaluate('''
            (function() {
                var btn = document.querySelector('.purchase-detail__next');
                if (btn && !btn.disabled) {
                    btn.click();
                    return true;
                }
                return false;
            })()
        ''')
        if next_result:
            debug.log("[FAMI HOME] Next button clicked on cart page")
            return True
        else:
            debug.log("[FAMI HOME] Next button not found or disabled")
            return False

    # 2. Ticket selection page
    if page_type == 'ticket':
        if is_new_page_type:
            debug.log("[FAMI HOME] Detected ticket selection page")
        return await nodriver_fami_ticket_select(tab, config_dict)

    # 3. Area selection page
    if page_type == 'area':
        if is_new_page_type:
            debug.log("[FAMI HOME] Detected area selection page")
        if config_dict["area_auto_select"].get("enable", True):
            is_area_selected = await nodriver_fami_date_to_area(tab, config_dict, last_activity_url)

            if not is_area_selected:
                auto_reload_interval = util.get_reload_interval(config_dict, default=5)
                if auto_reload_interval > 0:
                    debug.log(f"[FAMI HOME] No area selected, waiting {auto_reload_interval}s before retry...")
                    await tab.sleep(auto_reload_interval)

            return is_area_selected
        return False

    # 4. Date selection page (default)
    if config_dict["date_auto_select"].get("enable", True):
        is_date_selected = await nodriver_fami_date_auto_select(
            tab, config_dict, last_activity_url
        )
        return is_date_selected

    return False

async def _fami_order_step(tab):
    """Which Sales step is on screen: 'cart' (.purchase-detail, order held),
    'ticket' (.ticket__title), '' for anything else (date / area / a blank
    re-render), or None when the page cannot be read."""
    try:
        step = await tab.evaluate(
            "document.querySelector('.purchase-detail') ? 'cart'"
            " : (document.querySelector('.ticket__title') ? 'ticket' : '')")
    except Exception:
        return None
    return step if step in ('cart', 'ticket', '') else None


def _fami_notify_order(config_dict, debug):
    """Stage 10: order sound and Discord/Telegram notifications, once per order visit.

    The cart holds the order for 10 minutes (site 購票須知 #11) and the ticket
    status reads 準備繳款, so reaching it means the tickets are secured and the
    user has to pay in time. Notifications follow the user's settings: the
    sound switch here, the webhook / bot fields inside the send_* helpers.
    """
    if _state.get("played_sound_order"):
        return
    _state["played_sound_order"] = True
    debug.log("[FAMITICKET] Tickets held in the cart - pay within 10 minutes")
    if config_dict.get("advanced", {}).get("play_sound", {}).get("order", True):
        play_sound_while_ordering(config_dict)
    send_discord_notification(config_dict, "order", "FamiTicket")
    send_telegram_notification(config_dict, "order", "FamiTicket")


async def nodriver_famiticket_main(tab, url, config_dict):
    """
    FamiTicket main function - URL router
    """
    if not _state:
        _state.update({
            "fail_list": [],
            "last_activity": "",
            "payment_logged": False,
        })

    debug = util.create_debug_logger(config_dict)

    # The main loop calls this every ~0.1 s; log a URL once, not on every pass
    is_new_url = _state.get("last_logged_url") != url
    if is_new_url:
        _state["last_logged_url"] = url
        debug.log(f"[FAMITICKET MAIN] Processing URL: {url[:80]}...")

    result = False

    try:
        if '/Payment/' in url:
            _fami_notify_order(config_dict, debug)
            if not _state.get("payment_logged", False):
                debug.log("[FAMITICKET MAIN] Payment page detected - waiting for user to complete payment")
                _state["payment_logged"] = True
            return True

        if '/Sales/Home/Index/' not in url:
            _state["played_sound_order"] = False
            _state["last_page_type"] = ""

        if '/Home/User/SignIn' in url and '/SignInCheck' not in url:
            fami_account = config_dict["accounts"].get("fami_account", "")
            if len(fami_account) > 4:
                result = await nodriver_fami_login(tab, config_dict)

        elif '/Home/Activity/Info/' in url:
            _state["last_activity"] = url
            result = await nodriver_fami_activity(tab, config_dict)

            is_verify_success, _state["fail_list"] = await nodriver_fami_verify(
                tab, config_dict, _state["fail_list"]
            )

        elif '/Sales/Home/Index/' in url:
            order_step = await _fami_order_step(tab)
            if order_step == 'cart':
                _state["submit_time"] = 0
                _fami_notify_order(config_dict, debug)
            elif order_step == 'ticket':
                # Only the ticket step means a new order can follow. A failed
                # read or the blank re-render on the way to /Payment/ keeps the
                # flag, so one held order notifies once.
                _state["played_sound_order"] = False
            if config_dict["date_auto_select"].get("enable", True):
                result = await nodriver_fami_home_auto_select(
                    tab, config_dict, _state["last_activity"]
                )

        elif url.endswith('/Home/') or url.endswith('/Home'):
            homepage = config_dict.get("homepage", "")
            # Login lands on /Home/; go back to the event page
            if '/Home/Activity/Info/' in homepage:
                result = await _fami_redirect_home_throttled(tab, homepage, config_dict, debug)
            elif '/Sales/Home/Index/' in homepage:
                # The Sales guid is a session link made by 我要購票
                # (ToWaiting -> ToBuy -> ToCheckPref -> ToSales); opened
                # directly it bounces to /Home, so it cannot be a target.
                if not _state.get("sales_homepage_warned"):
                    _state["sales_homepage_warned"] = True
                    print(CONST_FAMI_SALES_HOMEPAGE_REMINDER)
                    debug.log("[FAMITICKET MAIN] homepage is a Sales session link and bounces to /Home")
            elif is_new_url:
                debug.log("[FAMITICKET MAIN] On homepage, no redirect needed")

        else:
            if is_new_url:
                debug.log("[FAMITICKET MAIN] Unknown URL pattern, clearing fail_list")
            _state["fail_list"] = []

    except Exception as exc:
        debug.log(f"[FAMITICKET MAIN] Error: {str(exc)}")

    return result
