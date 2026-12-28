#encoding=utf-8
# =============================================================================
# KHAM Platform Module
# Extracted from nodriver_tixcraft.py during modularization (Phase 1)
# Contains: kham.com.tw, ticket.com.tw, udnfunlife.com (kham family)
# Also includes shared seat selection functions (nodriver_ticket_seat_*)
# =============================================================================

import asyncio
import base64
import json
import os
import random
import re
import time
import traceback
import urllib.parse
import webbrowser

from zendriver import cdp

import util
from nodriver_common import (
    asyncio_sleep_with_pause_check,
    check_and_handle_pause,
    find_row_by_keyword,
    get_card_prefix,
    is_page_reload_enabled,
    CONST_NATIVE_INPUT_SETTER_JS,
    nodriver_check_checkbox,
    nodriver_force_check_checkbox,
    nodriver_check_modal_dialog_popup,
    nodriver_get_captcha_image_from_dom_snapshot,
    play_sound_while_ordering,
    send_discord_notification,
    send_telegram_notification,
    wait_before_reload,
    write_question_to_file,
    CONST_FROM_TOP_TO_BOTTOM,
    CONST_MAXBOT_ANSWER_ONLINE_FILE,
    CONST_MAXBOT_INT28_FILE,
)

__all__ = [
    "nodriver_kham_login",
    "nodriver_kham_go_buy_redirect",
    "nodriver_kham_check_realname_dialog",
    "nodriver_kham_allow_not_adjacent_seat",
    "nodriver_kham_switch_to_auto_seat",
    "nodriver_kham_check_captcha_text_error",
    "nodriver_kham_product",
    "nodriver_kham_date_auto_select",
    "nodriver_kham_keyin_captcha_code",
    "nodriver_kham_area_auto_select",
    "nodriver_kham_auto_ocr",
    "nodriver_kham_captcha",
    "nodriver_kham_performance",
    "nodriver_kham_main",
    "nodriver_ticket_login",
    "nodriver_kham_seat_type_auto_select",
    "nodriver_kham_seat_auto_select",
    "nodriver_kham_seat_main",
    "nodriver_kham_handle_seat_unavailable",
    "nodriver_udn_seat_auto_select",
    "nodriver_udn_seat_select_ticket_type",
    "nodriver_udn_seat_main",
    "nodriver_udn_seat_page_main",
    "nodriver_udn_login",
    "nodriver_ticket_seat_type_auto_select",
    "nodriver_ticket_seat_auto_select",
    "nodriver_ticket_seat_main",
    "nodriver_ticket_check_seat_taken_dialog",
    "nodriver_ticket_close_dialog_with_retry",
    "nodriver_ticket_allow_not_adjacent_seat",
    "nodriver_ticket_switch_to_auto_seat",
    "is_ticket_com_tw_url",
    "is_utk_rwd_url",
]

# Seconds to let a reloaded page settle before reading its DOM: tab.reload()
# returns once CDP sends Page.reload, before the new document parses (~200ms on
# UTK0204). Same 0.5s nodriver_kham_date_auto_select waits after its reload.
CONST_KHAM_RELOAD_SETTLE = 0.5

# Login page (UTK1306) captcha: field #CHK, image #chk_pic. A wrong answer
# reloads the image with a new ts= in its src.
CONST_KHAM_LOGIN_CAPTCHA_LENGTH = 4
CONST_KHAM_LOGIN_CAPTCHA_VALUE_JS = '(() => { const el = document.querySelector("#CHK"); return el ? el.value : ""; })()'
CONST_KHAM_LOGIN_CAPTCHA_SRC_JS = '(() => { const el = document.getElementById("chk_pic"); return el ? el.src : ""; })()'
CONST_KHAM_LOGIN_CAPTCHA_CLEAR_JS = '(() => { const el = document.querySelector("#CHK"); if (el) el.value = ""; return !!el; })()'

# Stage 10 with auto-submit off: which load of the order page this is, its
# captcha image (a refused answer swaps it without a reload), and whether the
# captcha still has no answer.
CONST_KHAM_ORDER_PAGE_JS = '''
(() => {
    const field = document.querySelector('#CHK, #ctl00_ContentPlaceHolder1_CHK');
    const img = document.getElementById('chk_pic');
    return {
        page: location.href + '|' + performance.timeOrigin,
        image: img ? img.src : '',
        unanswered: !!field && ['', '驗證碼'].includes(field.value.trim())
    };
})()
'''

CONST_KHAM_COUNT_SET_JS = '''
(() => Array.from(document.querySelectorAll(
        '#AMOUNT, div.qty-select input[type="text"], select[id*="AMOUNT_DDL"]'))
    .some((el) => parseInt(el.value) > 0))()
'''

# UDN login popup (#yd_login), on every page. The site's own globals: _ul is '0'
# while logged out, chkType is '1' for the 4-character image captcha and '2' for
# reCAPTCHA. The site has switched between the two, so both are handled.
CONST_UDN_LOGIN_STATE_JS = '''
(() => {
    const popup = document.querySelector('#yd_login');
    const item = document.querySelector('.yd_mainNav-member .yd_mainNav-subList li');
    const field = document.querySelector('#MasterLogin_CHK');
    const img = document.querySelector('#masterlogin_chk_pic');
    return {
        loggedIn: typeof _ul !== 'undefined' ? String(_ul) !== '0'
            : !!item && getComputedStyle(item).display === 'none',
        open: !!popup && popup.classList.contains('active'),
        recaptcha: typeof chkType !== 'undefined' ? String(chkType) === '2' : !field,
        captcha: field ? field.value.trim() : '',
        imageReady: !!img && img.complete && img.naturalWidth > 0,
        loadedAt: performance.timeOrigin
    };
})()
'''
CONST_UDN_LOGIN_IMAGE_JS = '''
(() => {
    const img = document.querySelector('#masterlogin_chk_pic');
    if (!img || !img.complete || !img.naturalWidth) return null;
    const canvas = document.createElement('canvas');
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    canvas.getContext('2d').drawImage(img, 0, 0);
    return canvas.toDataURL();
})()
'''
CONST_UDN_LOGIN_MAX_TRIES = 5
CONST_UDN_LOGIN_WAIT = 8
CONST_UDN_CART_WAIT = 15

# The site shows every notice in #dialog-message (jQuery UI): alert1() has one
# Ok button, confirm1() has 是/否.
CONST_UDN_MESSAGE_JS = '''
(() => {
    const box = document.querySelector('#dialog-message');
    if (!box || box.getClientRects().length === 0) return { text: '', buttons: 0 };
    const dialog = box.closest('.ui-dialog');
    return {
        text: box.textContent.trim(),
        buttons: dialog ? dialog.querySelectorAll('.ui-dialog-buttonset button').length : 0
    };
})()
'''

# UDN seat page (UTK0205). A picked seat's class is "empty selected"; "booked"
# and "SeatAddCart" are seats already in this visitor's cart.
CONST_UDN_SEAT_STATE_JS = '''
(() => {
    const cartCount = document.querySelector('[id$="SHOPPING_CART_COUNT"]');
    const limit = document.querySelector('[id$="QUANTITY_LIMIT"]');
    return {
        selected: document.querySelectorAll('#TBL td.selected').length,
        inCart: Math.max(document.querySelectorAll('#TBL td.booked, #TBL td.SeatAddCart').length,
                         parseInt(cartCount && cartCount.value) || 0),
        limit: parseInt(limit && limit.value) || 0
    };
})()
'''

# Seat mode on the kham area page (#458): see _kham_read_seat_mode. buyC left
# unset 300 ms after DOMContentLoaded means the page has no ready handler that
# sets it, and Send() then routes to 電腦配位.
CONST_KHAM_SEAT_MODE_JS = '''
(() => {
    if (!document.querySelector('#BUY_TYPE_2')) return 'none';
    if (typeof buyC === 'undefined') {
        const nav = performance.getEntriesByType('navigation')[0];
        const dcl = nav ? nav.domContentLoadedEventEnd : 0;
        if (document.readyState === 'loading' || !dcl || performance.now() - dcl < 300) {
            return 'loading';
        }
        return 'auto';
    }
    return String(buyC) === '2' ? 'auto' : 'manual';
})()
'''
CONST_KHAM_SEAT_MODE_TIMEOUT = 1.5
CONST_KHAM_SEAT_MODE_POLL = 0.1

# Presale box shown by VipSellCheck() after 立即訂購 on UTK0201_00 (#456).
# The home page also has a .popoutBG (an ad banner), so the box is only the
# one holding #ID1 and a DoVIPLogin 送出. #TR2 (#ID2) is shown only for the
# account + password kind (AUTHENTICATION_TYPE 1). The banner may come first in
# the DOM, so every .popoutBG is checked, not just the first.
CONST_KHAM_VIP_POPUP_FIND_JS = '''
    const findVipPopup = () => Array.from(document.querySelectorAll('.popoutBG')).find((el) =>
        getComputedStyle(el).display !== 'none'
        && el.querySelector('#ID1') && el.querySelector('#L_ID1')
        && el.querySelector('button[onclick*="DoVIPLogin"]')) || null;
'''
CONST_KHAM_VIP_POPUP_JS = '''
(() => {''' + CONST_KHAM_VIP_POPUP_FIND_JS + '''
    const popup = findVipPopup();
    if (!popup) return { open: false };
    const input = popup.querySelector('#ID1');
    const label = popup.querySelector('#L_ID1');
    const tr2 = popup.querySelector('#TR2');
    return {
        open: true,
        label: (label.textContent || '').trim(),
        twoField: !!tr2 && getComputedStyle(tr2).display !== 'none',
        hasValue: input.value.length > 0,
    };
})()
'''
# 更新票數 on the kham area page (#457): refreshArea() rebuilds #salesTable by
# AJAX. Only used when idle (isClick false), as refreshArea() ignores a call
# while a request is in flight.
CONST_KHAM_REFRESH_AREA_SELECTOR = 'div.btn-update[onclick*="refreshArea"]'
CONST_KHAM_REFRESH_AREA_READY_JS = '''
(() => !!document.querySelector('div.btn-update[onclick*="refreshArea"]')
    && typeof refreshArea === 'function'
    && !!document.querySelector('#salesTable')
    && (typeof isClick === 'undefined' || !isClick))()
'''
CONST_KHAM_REFRESH_AREA_TIMEOUT = 3.0

# Native alerts closed automatically (#452): only "area/seats gone" wording.
CONST_KHAM_SOLD_OUT_ALERT_KEYWORDS = ("已售完", "售完", "已無可配座位", "無可配座位", "已被購買", "別人搶先一步")

CONST_KHAM_VIP_CODE_KEYWORDS = ("會員", "序號", "代碼", "優惠", "驗證碼", "驗証碼")
CONST_KHAM_VIP_CARD_KEYWORDS = ("信用卡", "卡號", "creditcard")
# Generic code words, checked after the card words: "信用卡認證" stays a card.
CONST_KHAM_VIP_WEAK_CODE_KEYWORDS = ("認證", "通關", "代號", "通行碼", "兌換碼", "折扣碼", "入場碼", "presale", "code")
CONST_KHAM_VIP_CARD_LENGTH_RE = re.compile(r"前([6６六8８八])[碼位]")
CONST_KHAM_VIP_CARD_DIGITS = {"6": 6, "６": 6, "六": 6, "8": 8, "８": 8, "八": 8}
# Tries to fill and send the presale box before it is left to the user.
CONST_KHAM_VIP_SEND_MAX_TRIES = 3


def _parse_udn_remaining(row_html):
    """Seats left in a UDN UTK0204 area row, None when the row does not say."""
    tag = re.search(r'<input[^>]*\bname=["\']remain["\'][^>]*>', row_html)
    value = re.search(r'\bvalue=["\'](\d+)["\']', tag.group(0)) if tag else None
    return int(value.group(1)) if value else None


def _parse_remaining_seats(row_text):
    """Remaining seats for an area row - the last column of the kham table.

    Reads the whole trailing token ("... 4,280 50" -> 50), not the last
    character. Returns None when that token is not a number (button label,
    empty cell, sold-out marker); callers treat None as "unknown, let it through".
    """
    if not row_text:
        return None
    tokens = row_text.split()
    if not tokens:
        return None
    candidate = tokens[-1].replace(',', '')
    return int(candidate) if candidate.isdigit() else None


# The only reply meaning the order reached the cart; anything else (bad or empty
# captcha, no seat chosen) is a failure. An allowlist, since the exact
# wrong-captcha wording is unknown.
CONST_KHAM_CART_SUCCESS_KEYWORDS = ("加入購物車",)


def _is_cart_success_message(dialog_text):
    """True when a post-submit dialog says the order reached the cart.

    kham answers an add-to-cart over AJAX with JavaScript rather than
    navigating, so the dialog text is the only immediate signal.
    """
    if not dialog_text:
        return False
    return any(kw in dialog_text for kw in CONST_KHAM_CART_SUCCESS_KEYWORDS)


# Module-level state (replaces global kham_dict)
CONST_KHAM_CHECKOUT_PATH = '/utk02/utk0206_.aspx'

_state = {}


# ====================================================================================
# UTK RWD sites: 中職售票 (中信兄弟 / 味全龍 / 富邦悍將) and the basketball teams on the
# same system (中信特攻 under tix.ctbcsports.com/DEA, 臺北富邦勇士)
# The ASP.NET Core rewrite of the kham UTK system. Pages keep the kham ids
# (#CHK, setType, table#TBL, addShoppingCart, #dialog-message) but drop the
# /application/utkNN/ prefix and .aspx (/UTK0201_?PRODUCT_ID=), may sit under a
# virtual directory (/BROTHERS/UTK0201_), and log in through a popup that every
# page carries (#MASTER_ACCOUNT, #MASTER_PASSWORD, #MASTER_CHK, doMasterLogin()).
# ====================================================================================

# The sites (中職 teams + basketball teams on the same system), keyed by host.
# cookie_prefix picks the cookies taken from accounts.cpbl_cookie for that host,
# so one pasted string never hands one team's session cookies to another team's site.
CONST_UTK_RWD_TENANTS = {
    "tix.ctbcsports.com": {"cookie_prefix": "CTBC_"},       # 中信兄弟 (+ /DEA 中信特攻)
    "tix.wdragons.com": {"cookie_prefix": "WDRAGONS|"},     # 味全龍
    "guardians.fami.life": {"cookie_prefix": "FBGUARDIANS|"},  # 富邦悍將
    "tix.fubonbraves.com": {"cookie_prefix": "FUBONBRAVES|"},  # 臺北富邦勇士 (PLG)
}
CONST_UTK_RWD_PAGE_PATTERN = re.compile(r"UTK(\d{2})(\d{2})_(\w*)", re.IGNORECASE)
CONST_UTK_RWD_HOME_PAGE = "utk0101_"
# 味全龍's cart is /UTK0206_02, the other two /UTK0206_: both are the checkout.
CONST_UTK_RWD_CART_PAGE = "utk0206_"
# Pages that add to cart; a guest there only gets "【帳號】不為空值！" back.
CONST_UTK_RWD_ORDER_PAGES = ("/utk0205_.aspx", "/utk0202_.aspx", "/utk0201_001.aspx")
# The popup copy lists every performance; the inline table stops at four.
CONST_UTK_RWD_DATE_ROW_SELECTORS = (
    "#PerformanceListTable_popup table.ss tr",
    "#PerformanceListTable table.ss tr",
)
CONST_UTK_RWD_AREA_ROW_SELECTOR = "table.f1 > tbody > tr.saleTr"
# A free RWD seat has no class: it is a #TBL cell drawn with seat-empty_N.png
# (N = facing) and titled with the seat name; taken seats get no title.
CONST_UTK_RWD_EMPTY_SEAT_IMG = "seat-empty_"
# Basketball courts (host + path prefix). Their seat maps keep the venue map's
# orientation, so a section left of the court centre has its central seats on
# the right of its seat map. Seat numbers do not say this: 新莊 numbers grow
# outward from the centre line, 和平 counts along each side (checked 2026-11-19).
CONST_UTK_RWD_COURT_SITES = ("tix.ctbcsports.com/dea/", "tix.fubonbraves.com/")
# A section whose centre lies within this fraction of the map width from the
# map's middle counts as central: pick from the middle of its rows.
CONST_UTK_RWD_COURT_CENTRE_BAND = 0.08
# Wrong OCR reads are expected, but a wrong password must not lock the account.
CONST_UTK_RWD_LOGIN_MAX_TRIES = 5
CONST_UTK_RWD_LOGIN_RETRY_SEC = 3.0


def get_utk_rwd_tenant(url_or_host):
    """The CONST_UTK_RWD_TENANTS entry for a URL or a bare host, else None."""
    text = (url_or_host or "").strip().lower()
    host = urllib.parse.urlsplit(text).hostname if "//" in text else text.split(":")[0]
    return CONST_UTK_RWD_TENANTS.get(host or "")


def is_utk_rwd_url(url_or_host):
    """True for a page (or host) of one of the 中職 UTK RWD ticketing sites."""
    return get_utk_rwd_tenant(url_or_host) is not None


def is_ticket_com_tw_url(url):
    """True for a 年代售票 page; famiticket.com.tw also contains the text ticket.com.tw."""
    return util.is_site_url(url, "ticket.com.tw")


def is_utk_rwd_court_url(url):
    """True for a page of a basketball team's UTK RWD site (see CONST_UTK_RWD_COURT_SITES)."""
    parts = urllib.parse.urlsplit((url or "").strip().lower())
    location = f"{parts.hostname or ''}{parts.path}"
    return any(location.startswith(site) for site in CONST_UTK_RWD_COURT_SITES)


def normalize_utk_rwd_url(url):
    """Rewrite an RWD URL into the kham .aspx layout, for page-type checks only.

    https://tix.ctbcsports.com/BROTHERS/UTK0201_?PRODUCT_ID=X
      -> https://tix.ctbcsports.com/application/utk02/utk0201_.aspx?PRODUCT_ID=X
    so the kham checks ('utk0201_.aspx?product_id=', len(url.split('/')) == 6,
    url.split('/')[5]) read RWD pages as they are. Never navigate to the
    result: the RWD sites serve no such path. Other URLs come back untouched.
    """
    if not is_utk_rwd_url(url):
        return url
    parts = urllib.parse.urlsplit(url)
    segments = [s for s in parts.path.split("/") if s]
    page = segments[-1] if segments else ""
    match = CONST_UTK_RWD_PAGE_PATTERN.fullmatch(page)
    if match:
        group = match.group(1)
        name = f"utk{group}{match.group(2)}_"
        if name != CONST_UTK_RWD_CART_PAGE:
            name += match.group(3).lower()
    elif not segments or (len(segments) == 1 and page.isalpha()):
        # Site root or a bare virtual directory (/BROTHERS): both serve the home page.
        group, name = "01", CONST_UTK_RWD_HOME_PAGE
    else:
        return url  # /PerformanceListControl, /Home/pic, legacy .aspx paths
    # A '/' in the query (STARTDATE=2026/10/17) would shift the split('/') indexes.
    query = parts.query.replace("/", "%2F")
    normalized = f"{parts.scheme}://{parts.netloc}/application/utk{group}/{name}.aspx"
    return normalized + (f"?{query}" if query else "")


def parse_cookie_string(raw):
    """Split a pasted cookie string ("a=1; b=2") into (name, value) pairs.

    Takes a leading "Cookie:" and newlines between pairs; a value keeps any '='
    it contains; a repeated name keeps its last value.
    """
    text = (raw or "").strip()
    if text.lower().startswith("cookie:"):
        text = text[len("cookie:"):]
    pairs = {}
    for chunk in re.split(r"[;\r\n]+", text):
        name, sep, value = chunk.partition("=")
        name = name.strip()
        if sep and name:
            pairs[name] = value.strip()
    return list(pairs.items())


def filter_utk_rwd_cookies(pairs, url):
    """Keep the pairs named with the current site's cookie prefix only."""
    tenant = get_utk_rwd_tenant(url)
    if tenant is None:
        return []
    prefix = tenant["cookie_prefix"]
    return [(name, value) for name, value in pairs if name.startswith(prefix)]


def _pick_utk_rwd_amount_row(rows, config_dict, match_area_keyword=True):
    """The UTK0202 ticket row to buy, or None when none fits.

    rows: [{"key", "area", "type", "left"}] for the rows still on sale. Rows hit
    by keyword_exclude, or with fewer seats left than ticket_number, drop out.
    With match_area_keyword the area keywords are tried in order (space = AND)
    and a miss falls back to area_auto_select.mode only if area_auto_fallback.
    """
    ticket_number = int(config_dict.get("ticket_number", 1))
    candidates = []
    for row in rows or []:
        text = f"{row.get('area', '')} {row.get('type', '')}".strip()
        if not row.get("key") or util.reset_row_text_if_match_keyword_exclude(config_dict, text):
            continue
        left = str(row.get("left", "")).strip()
        if left.isdigit() and int(left) < ticket_number:
            continue
        candidates.append((row, util.format_keyword_string(text)))
    if not candidates:
        return None
    area_select = config_dict.get("area_auto_select", {})
    keyword = area_select.get("area_keyword", "").strip() if match_area_keyword else ""
    if keyword:
        for item in util.parse_keyword_string_to_array(keyword):
            words = [util.format_keyword_string(w) for w in item.split(" ") if w]
            for row, text in candidates:
                if words and all(w in text for w in words):
                    return row
        if not config_dict.get("area_auto_fallback", False):
            return None
    mode = area_select.get("mode", CONST_FROM_TOP_TO_BOTTOM)
    return util.get_target_item_from_matched_list([row for row, _ in candidates], mode)


CONST_UTK_RWD_LOGIN_STATE_JS = '''
    (() => (typeof _ul === 'undefined') ? null : String(_ul))()
'''

CONST_UTK_RWD_CLOSE_DIALOG_JS = '''
    (() => {
        const wraps = Array.from(document.querySelectorAll('div.ui-dialog'));
        const open = wraps.find((w) => window.getComputedStyle(w).display !== 'none');
        const btn = open ? open.querySelector('div.ui-dialog-buttonset > button.ui-button') : null;
        if (btn) btn.click();
        return !!btn;
    })()
'''

CONST_UTK_RWD_LOGIN_OPEN_JS = '''
    (() => {
        const btn = document.querySelector('#userbutton');
        if (!btn || !document.querySelector('#MASTER_ACCOUNT')) return false;
        // The site's own "please log in" path: opens #popupuser and loads #master_chk_pic.
        btn.click();
        const img = document.querySelector('#master_chk_pic');
        const refresh = document.querySelector('#master_chang_pic');
        if (img && !img.getAttribute('src') && refresh) refresh.click();
        return true;
    })()
'''

CONST_UTK_RWD_LOGIN_REFRESH_CAPTCHA_JS = '''
    (() => {
        const refresh = document.querySelector('#master_chang_pic');
        if (refresh) refresh.click();
        return !!refresh;
    })()
'''

CONST_UTK_RWD_LOGIN_CAPTCHA_JS = '''
    (() => {
        const img = document.querySelector('#master_chk_pic');
        if (!img || !img.getAttribute('src') || !img.complete || !img.naturalWidth) return null;
        const canvas = document.createElement('canvas');
        canvas.width = img.naturalWidth;
        canvas.height = img.naturalHeight;
        canvas.getContext('2d').drawImage(img, 0, 0);
        return canvas.toDataURL();
    })()
'''

CONST_UTK_RWD_AMOUNT_ROWS_JS = '''
    (() => Array.from(document.querySelectorAll('input.numbox[type="number"][id="AMOUNT"]')).map((input) => {
        const key = input.getAttribute('key') || '';
        const read = (suffix) => {
            const el = document.getElementById(key + suffix);
            return el ? el.value : '';
        };
        return { key: key, area: read('_PRICE_AREA_NAME'), type: read('_NAME'), left: read('_LAST_AMOUNT') };
    }))()
'''


async def _utk_rwd_login_state(tab):
    """'in' or 'out' from the page's _ul flag ('0' is a guest: the test the
    site's own scripts use); None while the page has not defined it."""
    try:
        flag = await tab.evaluate(CONST_UTK_RWD_LOGIN_STATE_JS)
    except Exception:
        return None
    if flag is None or not isinstance(flag, (str, int)):
        return None
    return "out" if str(flag) == "0" else "in"


async def _utk_rwd_wait_for(tab, script, timeout):
    """Poll a page condition; the RWD lists and maps arrive by XHR after load."""
    for _ in range(max(1, int(timeout / 0.2))):
        try:
            if await tab.evaluate(script):
                return True
        except Exception:
            pass
        await tab.sleep(0.2)
    return False


def _utk_rwd_note_once(debug, key, message):
    """Log a waiting-state message once instead of on every main-loop pass."""
    notes = _state.setdefault("utk_rwd_notes", set())
    if key not in notes:
        notes.add(key)
        debug.log(message)


async def nodriver_utk_rwd_cookie_login(tab, config_dict, url):
    """Issue #437: log in with accounts.cpbl_cookie on the current RWD site.

    Only cookies named with this site's prefix are set, host-only on this host,
    after deleting same-name cookies; the page reloads once and _ul tells whether
    the session took. Logs carry cookie counts, never cookie values.
    """
    debug = util.create_debug_logger(config_dict)
    raw = config_dict.get("accounts", {}).get("cpbl_cookie", "")
    pairs = filter_utk_rwd_cookies(parse_cookie_string(raw), url)
    host = urllib.parse.urlsplit(url).hostname
    if not pairs:
        debug.log(f"[CPBL COOKIE] 中職售票 Cookie has no cookie for {host}")
        return False
    site_url = f"https://{host}/"
    try:
        for name, value in pairs:
            await tab.send(cdp.network.delete_cookies(name=name, url=site_url))
            await tab.send(cdp.network.set_cookie(
                name=name, value=value, url=site_url, path="/", secure=True,
                http_only=True, same_site=cdp.network.CookieSameSite.LAX))
        debug.log(f"[CPBL COOKIE] Set {len(pairs)} cookie(s) on {host}, reloading")
        await tab.reload()
    except Exception as exc:
        debug.log(f"[CPBL COOKIE] Cookie injection failed: {type(exc).__name__}")
        return False
    # A read right after reload() can still see the old document.
    await tab.sleep(1.0)
    await _utk_rwd_wait_for(tab, CONST_UTK_RWD_LOGIN_STATE_JS, 4.0)
    is_logged_in = await _utk_rwd_login_state(tab) == "in"
    debug.log(f"[CPBL COOKIE] Logged in after cookie: {is_logged_in}")
    return is_logged_in


async def _utk_rwd_read_login_captcha(tab):
    """The popup captcha as PNG bytes, once #master_chk_pic has loaded."""
    for _ in range(10):
        data_url = await tab.evaluate(CONST_UTK_RWD_LOGIN_CAPTCHA_JS)
        if isinstance(data_url, str) and "," in data_url:
            return base64.b64decode(data_url.split(",", 1)[1])
        await tab.sleep(0.2)
    return None


async def nodriver_utk_rwd_login(tab, config_dict, ocr, account, password):
    """Log in through the RWD popup: open it, OCR #master_chk_pic, then call
    doMasterLogin(). Without OCR the popup is left filled for the user.
    Returns True once the login was submitted."""
    debug = util.create_debug_logger(config_dict)
    await tab.evaluate(CONST_UTK_RWD_CLOSE_DIALOG_JS)  # a previous wrong-captcha reply
    if not await tab.evaluate(CONST_UTK_RWD_LOGIN_OPEN_JS):
        debug.log("[CPBL LOGIN] Login popup not found on this page")
        return False
    answer = ""
    if ocr:
        img_bytes = await _utk_rwd_read_login_captcha(tab)
        try:
            # The captcha is uppercase letters and digits; the builtin model
            # answers in lowercase (issue #446).
            answer = (ocr.classification(img_bytes) or "").strip().upper() if img_bytes else ""
        except Exception as exc:
            debug.log(f"[CPBL LOGIN] OCR failed: {exc}")
        if len(answer) != 4:
            debug.log(f"[CPBL LOGIN] Unusable captcha read '{answer}', retrying with a new image")
            # LOGIN_OPEN_JS only loads an image while the popup has none, so ask
            # for the next one here or the retry reads this same image again.
            await tab.evaluate(CONST_UTK_RWD_LOGIN_REFRESH_CAPTCHA_JS)
            return False
    values = {"MASTER_ACCOUNT": account, "MASTER_PASSWORD": password}
    if answer:
        values["MASTER_CHK"] = answer
    submitted = await tab.evaluate(f'''
        (() => {{
            const values = {json.dumps(values)};
            for (const id of Object.keys(values)) {{
                const el = document.getElementById(id);
                if (!el) return false;
                el.value = values[id];
                el.dispatchEvent(new Event('input', {{ bubbles: true }}));
            }}
            if (!{json.dumps(bool(answer))} || typeof doMasterLogin !== 'function') return false;
            doMasterLogin();
            return true;
        }})()
    ''')
    # The account is a national ID or passport number: never log any part of it.
    debug.log("[CPBL LOGIN] " + (
        "submitted" if submitted is True else "filled; enter the captcha and log in by hand"))
    return submitted is True


async def nodriver_utk_rwd_ensure_login(tab, url, config_dict, ocr):
    """Keep the RWD session logged in. True means: skip this page this pass.

    Order (issue #437): accounts.cpbl_cookie once per site, then the popup with
    accounts.cpbl_account, at most CONST_UTK_RWD_LOGIN_MAX_TRIES submissions
    CONST_UTK_RWD_LOGIN_RETRY_SEC apart. A guest with nothing left to try may
    still browse, but order pages wait for a manual login.
    """
    if await _utk_rwd_login_state(tab) != "out":
        return False
    debug = util.create_debug_logger(config_dict)
    host = urllib.parse.urlsplit(url).hostname
    accounts = config_dict.get("accounts", {})
    cookie_hosts = _state.setdefault("utk_rwd_cookie_hosts", set())
    if accounts.get("cpbl_cookie", "").strip() and host not in cookie_hosts:
        cookie_hosts.add(host)
        await nodriver_utk_rwd_cookie_login(tab, config_dict, url)
        return True
    account = accounts.get("cpbl_account", "").strip()
    tries = _state.setdefault("utk_rwd_login_tries", {})
    count, last = tries.get(host, (0, 0.0))
    if account and count < CONST_UTK_RWD_LOGIN_MAX_TRIES:
        if time.time() - last >= CONST_UTK_RWD_LOGIN_RETRY_SEC:
            submitted = await nodriver_utk_rwd_login(
                tab, config_dict, ocr, account, accounts.get("cpbl_password", "").strip())
            # Without OCR the popup is the user's now: no refills over their typing.
            count = count + 1 if submitted else (count if ocr else CONST_UTK_RWD_LOGIN_MAX_TRIES)
            tries[host] = (count, time.time())
        return True
    if account:
        _utk_rwd_note_once(debug, f"gave_up:{host}", "[CPBL LOGIN] Automatic login stopped; please log in by hand")
    if any(page in url.lower() for page in CONST_UTK_RWD_ORDER_PAGES):
        _utk_rwd_note_once(debug, f"guest:{host}", "[CPBL LOGIN] Order page needs a logged-in member; waiting for login")
        return True
    return False


async def nodriver_utk_rwd_assign_ticket_number(tab, url, config_dict):
    """RWD UTK0202: pick the ticket row and raise its count to ticket_number.

    中信's date list links straight to a UTK0202 that lists every area of the
    performance, each with its own #AMOUNT, so the area keyword is matched here
    (area name + ticket type). A UTK0202 reached from an area click has its area
    fixed already: there only keyword_exclude applies. Sold-out areas render no
    #AMOUNT input, so they never become candidates.
    """
    debug = util.create_debug_logger(config_dict)
    rows = await tab.evaluate(CONST_UTK_RWD_AMOUNT_ROWS_JS)
    rows = rows if isinstance(rows, list) else []
    match_area = "performance_price_area_id=" not in url.lower()
    row = _pick_utk_rwd_amount_row(rows, config_dict, match_area)
    if row is None:
        debug.log(f"[CPBL AMOUNT] No ticket row fits ({len(rows)} on sale)")
        return False
    value = await tab.evaluate(f'''
        (() => {{
            const key = {json.dumps(row["key"])};
            const target = {int(config_dict["ticket_number"])};
            const input = Array.from(document.querySelectorAll('input.numbox[id="AMOUNT"]'))
                .find((el) => el.getAttribute('key') === key);
            if (!input) return null;
            for (let n = parseInt(input.value) || 0; n < target; n++) {{
                if (typeof opera1 === 'function') {{
                    opera1(key, true);
                }} else {{
                    input.value = String(n + 1);
                    input.dispatchEvent(new Event('change', {{ bubbles: true }}));
                }}
            }}
            return input.value;
        }})()
    ''')
    debug.log(f"[CPBL AMOUNT] {row.get('area', '')} {row.get('type', '')} -> {value}")
    return str(value or "0").isdigit() and int(value or 0) > 0


# ====================================================================================
# Kham Platform (kham.com.tw / ticket.com.tw / udnfunlife.com)
# ====================================================================================

async def nodriver_kham_login(tab, account, password, ocr=None, config_dict=None):
    """
    Kham platform login with OCR captcha support
    """
    ret = False
    debug = util.create_debug_logger(config_dict)

    # Find email/account input
    el_email = None
    try:
        el_email = await tab.query_selector('#ACCOUNT')
    except Exception as exc:
        debug.log("Find #ACCOUNT fail:", exc)

    # Input account
    is_email_sent = False
    if el_email:
        try:
            inputed_text = await tab.evaluate('document.querySelector("#ACCOUNT").value')
            if not inputed_text or len(inputed_text) == 0:
                await el_email.send_keys(account)
                is_email_sent = True
            else:
                if inputed_text == account:
                    is_email_sent = True
        except Exception as exc:
            debug.log("Input account fail:", exc)

    # Find password input
    el_pass = None
    if is_email_sent:
        try:
            el_pass = await tab.query_selector('table.login > tbody > tr > td > input[type="password"]')
        except Exception as exc:
            debug.log("Find password input fail:", exc)

    # Input password
    is_password_sent = False
    if el_pass:
        try:
            inputed_text = await tab.evaluate('document.querySelector("table.login > tbody > tr > td > input[type=password]").value')
            if not inputed_text or len(inputed_text) == 0:
                await el_pass.click()
                if len(password) > 0:
                    await el_pass.send_keys(password)
                    is_password_sent = True
            else:
                # A wrong captcha only swaps the image; the password stays,
                # and the retry still has to press login.
                is_password_sent = True
        except Exception as exc:
            debug.log("Input password fail:", exc)

    # nodriver_kham_captcha() may have filled #CHK already this round; typing
    # again would append to it. None: the field could not be read, so skip
    # this round rather than guess.
    captcha_value = await _kham_login_fresh_captcha_value(tab, debug)
    if captcha_value is None:
        return ret

    # Handle captcha with OCR
    is_captcha_sent = False
    if is_password_sent and ocr and len(captcha_value) == 0:
        try:
            debug.log("[KHAM LOGIN] Starting OCR captcha processing...")

            ocr_start_time = time.time()

            # Get captcha image using canvas
            img_base64 = None
            try:
                form_verifyCode_base64 = await tab.evaluate('''
                    (function() {
                        var canvas = document.createElement('canvas');
                        var context = canvas.getContext('2d');
                        var img = document.getElementById('chk_pic');
                        if (img != null) {
                            canvas.height = img.naturalHeight;
                            canvas.width = img.naturalWidth;
                            context.drawImage(img, 0, 0);
                            return canvas.toDataURL();
                        }
                        return null;
                    })();
                ''')

                if form_verifyCode_base64:
                    img_base64 = base64.b64decode(form_verifyCode_base64.split(',')[1])
            except Exception as exc:
                debug.log("[KHAM LOGIN] Canvas exception:", str(exc))

            # OCR recognition
            ocr_answer = None
            if img_base64:
                try:
                    ocr_answer = ocr.classification(img_base64)
                    ocr_done_time = time.time()
                    ocr_elapsed_time = ocr_done_time - ocr_start_time
                    debug.log(f"[KHAM LOGIN] OCR elapsed time: {ocr_elapsed_time:.3f}s")
                except Exception as exc:
                    debug.log("[KHAM LOGIN] OCR classification fail:", exc)

            # Input captcha answer
            if ocr_answer:
                ocr_answer = ocr_answer.strip()
                debug.log(f"[KHAM LOGIN] OCR answer: {ocr_answer}")

                if len(ocr_answer) == 4:
                    try:
                        # Find captcha input field
                        el_captcha = await tab.query_selector('#CHK')
                        if el_captcha:
                            await el_captcha.click()
                            await el_captcha.send_keys(ocr_answer)
                            is_captcha_sent = True
                            captcha_value = ocr_answer
                            debug.log("[KHAM LOGIN] Captcha filled successfully")
                    except Exception as exc:
                        debug.log("[KHAM LOGIN] Fill captcha fail:", exc)
                else:
                    debug.log(f"[KHAM LOGIN] Invalid captcha length: {len(ocr_answer)}, expected 4")
                    # New image, or the next pass re-reads this one forever.
                    await nodriver_kham_refresh_captcha(tab, config_dict)
            else:
                debug.log("[KHAM LOGIN] OCR answer is None")

        except Exception as exc:
            debug.log("[KHAM LOGIN] Captcha processing exception:", exc)

    # Click login button: once per captcha image and answer, so a wrong answer
    # is not re-sent every round while the page loads the next image.
    if is_password_sent and len(captcha_value) == CONST_KHAM_LOGIN_CAPTCHA_LENGTH:
        try:
            captcha_src = await tab.evaluate(CONST_KHAM_LOGIN_CAPTCHA_SRC_JS)
            submit_key = (captcha_src, captcha_value)
            if _state.get("kham_login_submitted") != submit_key:
                # Wait a bit for captcha to be filled
                if is_captcha_sent:
                    await tab.sleep(0.3)

                el_btn = await tab.query_selector('div.memberContent > p > a > button.red')
                if el_btn:
                    await el_btn.click()
                    _state["kham_login_submitted"] = submit_key
                    ret = True
                    debug.log("[KHAM LOGIN] Login button clicked")
        except Exception as exc:
            debug.log("Click login button fail:", exc)

    return ret


async def _kham_login_captcha_value(tab):
    """Stage 2: the text already in the login captcha field (#CHK), or None
    when it could not be read."""
    try:
        value = await tab.evaluate(CONST_KHAM_LOGIN_CAPTCHA_VALUE_JS)
    except Exception:
        return None
    value = (value or "").strip()
    # The field may show its placeholder text as a value.
    return "" if value == "驗證碼" else value


async def _kham_login_fresh_captcha_value(tab, debug):
    """Stage 2: the #CHK text to use for the image now shown, "" when the field
    needs a new answer, None when the page could not be read (skip the round).

    A wrong answer swaps the image but may keep the old text in #CHK. That
    text was already rejected; with the new image it would form a new submit
    key and go out again, so it is cleared for a fresh OCR read.
    """
    captcha_value = await _kham_login_captcha_value(tab)
    submitted = _state.get("kham_login_submitted")
    if not captcha_value or not submitted or submitted[1] != captcha_value:
        return captcha_value
    try:
        if await tab.evaluate(CONST_KHAM_LOGIN_CAPTCHA_SRC_JS) == submitted[0]:
            return captcha_value
        await tab.evaluate(CONST_KHAM_LOGIN_CAPTCHA_CLEAR_JS)
    except Exception as exc:
        debug.log(f"[KHAM LOGIN] Stale captcha check failed: {exc}")
        return None
    debug.log("[KHAM LOGIN] Captcha image changed, cleared the rejected answer")
    return ""

async def nodriver_kham_go_buy_redirect(tab, domain_name):
    """
    Click the "Go Buy" button on product page
    """
    is_button_clicked = False

    if util.is_site_url(domain_name, 'kham.com.tw'):
        my_css_selector = 'div#content > p > a > button[onclick].red'
    elif util.is_site_url(domain_name, 'ticket.com.tw'):
        my_css_selector = 'div.row > div > a.btn.btn-order.btn-block'
    elif util.is_site_url(domain_name, 'udnfunlife.com'):
        # UDN fast buy button uses nexturl attribute instead of onclick
        # Navigate directly to the nexturl for quick purchase (UTK0222_02)
        try:
            next_url = await tab.evaluate('''
                (() => {
                    const btn = document.querySelector('button[name="fastBuy"]');
                    if (btn) {
                        const nexturl = btn.getAttribute('nexturl');
                        if (nexturl) {
                            // Convert relative URL to absolute
                            if (nexturl.startsWith('../')) {
                                return window.location.origin + '/application/' + nexturl.replace('../', '');
                            } else if (nexturl.startsWith('/')) {
                                return window.location.origin + nexturl;
                            }
                            return nexturl;
                        }
                    }
                    return null;
                })()
            ''')

            if next_url:
                await tab.get(next_url)
                return True
        except:
            pass

        # Fallback to traditional buy button if fast buy not available
        my_css_selector = '#buttonBuy'
    else:
        return False

    try:
        el_btn = await tab.query_selector(my_css_selector)
        if el_btn:
            await el_btn.click()
            is_button_clicked = True
    except Exception as exc:
        pass

    return is_button_clicked

async def nodriver_kham_check_realname_dialog(tab, config_dict):
    """
    Check and handle realname notification dialog
    """
    debug = util.create_debug_logger(config_dict)
    is_realname_dialog_found = False

    try:
        el_message_text = await tab.evaluate('''
            (function() {
                const el = document.querySelector('div.ui-dialog > div#dialog-message.ui-dialog-content');
                return el ? el.textContent : null;
            })();
        ''')

        if el_message_text:
            debug.log("Dialog message:", el_message_text)

            # Check if it's realname notification
            if "個人實名制入場" in el_message_text or "實名制" in el_message_text:
                debug.log("Found realname dialog, clicking OK button...")

                # Click OK button using JavaScript for reliable jQuery UI event triggering
                click_result = await tab.evaluate('''
                    (function() {
                        const btn = document.querySelector('div.ui-dialog-buttonset > button.ui-button');
                        if (btn) {
                            btn.click();
                            return true;
                        }
                        return false;
                    })();
                ''')

                if click_result:
                    is_realname_dialog_found = True

                    # Wait for dialog to close (jQuery UI dialog animation)
                    await tab.sleep(0.5)

                    # Verify dialog is closed to prevent infinite loop
                    try:
                        for _ in range(10):
                            dialog_visible = await tab.evaluate('''
                                (function() {
                                    const dialog = document.querySelector('div.ui-dialog');
                                    if (!dialog) return false;
                                    const style = window.getComputedStyle(dialog);
                                    return style.display !== 'none';
                                })();
                            ''')
                            if not dialog_visible:
                                break
                            await tab.sleep(0.1)
                    except:
                        pass
    except Exception as exc:
        debug.log("Check realname dialog exception:", exc)

    return is_realname_dialog_found

async def nodriver_kham_allow_not_adjacent_seat(tab, config_dict):
    """
    Check the "allow not adjacent seat" checkbox
    """
    debug = util.create_debug_logger(config_dict)

    agree_checkbox = None
    try:
        agree_checkbox = await tab.query_selector('table.eventTABLE > tbody > tr > td > input[type="checkbox"]')
    except Exception as exc:
        debug.log("Find kham adjacent_seat checkbox exception:", exc)

    is_finish_checkbox_click = await nodriver_force_check_checkbox(tab, agree_checkbox)

    return is_finish_checkbox_click

async def _kham_read_seat_mode(tab):
    """Seat mode the area page will use: none / loading / auto / manual.

    Send() reads the page global buyC (1 = self-pick seat map UTK0205), not the
    button class. buyC is only set by the buttons' onclick; the page's jQuery
    ready handler clicks 自行選位 (buyC=1), and some events click 電腦配位 back
    100 ms later (live 2026-12-05, #458). Unset buyC routes to 電腦配位.
    """
    try:
        return await tab.evaluate(CONST_KHAM_SEAT_MODE_JS)
    except Exception:
        return None


def kham_vip_field_kind(label):
    """Which setting answers the presale box: 'code', 'card' or None (#456).

    Serial wording is checked first, as TicketPlus does, so "會員卡號" or
    "信用卡優惠序號" is a code and not a card prefix. Unknown wording ("帳號")
    is left to the user rather than spending the one submission. Generic
    words (認證/通關/code) rank below the card words. English labels such as
    "Presale Code" are matched in any case, spaces removed (#465).
    """
    text = re.sub(r"\s+", "", label or "").lower()
    if any(kw in text for kw in CONST_KHAM_VIP_CODE_KEYWORDS):
        return "code"
    if any(kw in text for kw in CONST_KHAM_VIP_CARD_KEYWORDS):
        return "card"
    if any(kw in text for kw in CONST_KHAM_VIP_WEAK_CODE_KEYWORDS):
        return "code"
    return None


def kham_vip_answer(config_dict, label):
    """Value for the presale box, or "" to leave it to the user (#456)."""
    kind = kham_vip_field_kind(label)
    if kind == "code":
        return config_dict.get("advanced", {}).get("discount_code", "").strip()
    if kind == "card":
        match = CONST_KHAM_VIP_CARD_LENGTH_RE.search(label or "")
        length = CONST_KHAM_VIP_CARD_DIGITS[match.group(1)] if match else 0
        return get_card_prefix(config_dict, length)
    return ""


async def nodriver_kham_vip_auto_fill(tab, config_dict):
    """Stage 8 for the presale box after 立即訂購 (mechanism 19, #456).

    Returns True while the box is open: the caller must not click 立即訂購
    again, since VipSellCheck() clears #ID1/#ID2 every time it runs. Each
    label/value pair is sent once until the page is left, so a rejected code
    does not loop; a send that fails is retried up to
    CONST_KHAM_VIP_SEND_MAX_TRIES times. A two-field box or a missing setting
    waits for the user.
    """
    debug = util.create_debug_logger(config_dict)
    try:
        popup = await tab.evaluate(CONST_KHAM_VIP_POPUP_JS)
    except Exception as exc:
        debug.log(f"[KHAM VIP] Popup check failed: {exc}")
        return False
    if not isinstance(popup, dict) or not popup.get("open"):
        return False

    label = popup.get("label", "")
    value = "" if popup.get("twoField") else kham_vip_answer(config_dict, label)
    sent = _state.setdefault("vip_sent", set())
    failures = _state.setdefault("vip_send_failures", {})
    key = (label, value)
    # A failed try may have filled #ID1 before it broke, so hasValue only
    # stops a first try (that text is the user's).
    typed = popup.get("hasValue") and not failures.get(key)
    if (not value or key in sent or typed
            or failures.get(key, 0) >= CONST_KHAM_VIP_SEND_MAX_TRIES):
        if _state.get("vip_waiting_label") != label:
            _state["vip_waiting_label"] = label
            debug.log(f"[KHAM VIP] Presale box '{label}' left for manual input")
        return True

    try:
        is_sent = await tab.evaluate(_kham_vip_submit_js(value))
    except Exception as exc:
        debug.log(f"[KHAM VIP] Submit failed: {exc}")
        is_sent = False
    if is_sent is True:
        sent.add(key)
        debug.log(f"[KHAM VIP] Presale box '{label}' filled ({len(value)} chars) and submitted")
        return True
    failures[key] = failures.get(key, 0) + 1
    debug.log(f"[KHAM VIP] Presale box '{label}' not submitted "
              f"(try {failures[key]}/{CONST_KHAM_VIP_SEND_MAX_TRIES})")
    return True


def _kham_vip_submit_js(value):
    """Fill #ID1 and press the box's 送出 (which calls DoVIPLogin)."""
    return f'''
        (function() {{
            {CONST_NATIVE_INPUT_SETTER_JS}
            {CONST_KHAM_VIP_POPUP_FIND_JS}
            const popup = findVipPopup();
            const input = popup && popup.querySelector('#ID1');
            const btn = popup && popup.querySelector('button[onclick*="DoVIPLogin"]');
            if (!input || !btn) return false;
            setNativeInputValue(input, {json.dumps(value)});
            btn.click();
            return true;
        }})()
    '''


async def _kham_refresh_area_counts(tab, config_dict):
    """Stage 3: press 更新票數 instead of reloading the area page (#457).

    refreshArea() re-fetches the rows by AJAX (DO_REFRESH_AREA) and rebuilds
    #salesTable; it sets the page's isClick until the reply arrives. Simple
    Wait order (Doc 13): wait the reload interval, then refresh. Returns False
    when the page has no such button or the refresh did not finish, so the
    caller falls back to a full reload.
    """
    debug = util.create_debug_logger(config_dict)
    try:
        if not await tab.evaluate(CONST_KHAM_REFRESH_AREA_READY_JS):
            return False
    except Exception:
        return False

    reload_interval = util.get_reload_interval(config_dict)
    if await asyncio_sleep_with_pause_check(max(reload_interval, CONST_KHAM_RELOAD_SETTLE), config_dict):
        return True
    try:
        btn = await tab.query_selector(CONST_KHAM_REFRESH_AREA_SELECTOR)
        if not btn:
            return False
        await btn.click()
    except Exception as exc:
        debug.log(f"[KHAM AREA] 更新票數 click failed: {exc}")
        return False

    deadline = time.time() + CONST_KHAM_REFRESH_AREA_TIMEOUT
    while time.time() < deadline:
        await asyncio.sleep(CONST_KHAM_SEAT_MODE_POLL)
        try:
            if await tab.evaluate("(() => typeof isClick !== 'undefined' && !isClick)()"):
                debug.log("[KHAM AREA] Area counts refreshed via 更新票數")
                return True
        except Exception:
            break
    # refreshArea() leaves isClick set when its request fails, which blocks
    # the button for good; a full reload resets the page.
    debug.log("[KHAM AREA] 更新票數 did not finish, falling back to reload")
    return False


def kham_should_dismiss_alert(dialog_type, message):
    """True for a native alert() the bot may close by itself (#452).

    Only plain alerts saying the area or seats are gone: closing one takes the
    single OK button, and the flow then re-picks. A confirm() or any other
    wording (checkout, payment, account) is left on screen for the user.
    """
    if str(dialog_type).lower() not in ("alert", "dialogtype.alert"):
        return False
    return any(kw in (message or "") for kw in CONST_KHAM_SOLD_OUT_ALERT_KEYWORDS)


async def _kham_register_alert_handler(tab, config_dict):
    """Stage 3: close kham's native sold-out alerts so the loop keeps going (#452).

    A native alert blocks the page's JavaScript, so every later evaluate on
    the tab waits and the bot looks frozen. Registered once per tab; never
    removed, since tab.remove_handlers() drops every dialog handler at once.
    """
    if _state.get("alert_handler_tab") is tab:
        return
    debug = util.create_debug_logger(config_dict)

    async def handle_kham_alert(event):
        if os.path.exists(util.get_instance_state_path(CONST_MAXBOT_INT28_FILE)):
            return
        dialog_type = getattr(event.type_, "value", event.type_)
        if not kham_should_dismiss_alert(dialog_type, event.message):
            debug.log(f"[KHAM ALERT] Left for the user: '{event.message}'")
            return
        try:
            await tab.send(cdp.page.handle_java_script_dialog(accept=True))
            debug.log(f"[KHAM ALERT] Sold-out alert closed: '{event.message}'")
        except Exception as exc:
            # -32602: already closed by the user or another handler.
            if "-32602" not in str(exc) and "No dialog is showing" not in str(exc):
                debug.log(f"[KHAM ALERT] Close failed: {exc}")

    try:
        tab.add_handler(cdp.page.JavascriptDialogOpening, handle_kham_alert)
        _state["alert_handler_tab"] = tab
    except Exception as exc:
        debug.log(f"[KHAM ALERT] [DEGRADED] Handler not registered: {exc}")


async def nodriver_kham_switch_to_auto_seat(tab, config_dict=None):
    """Stage 5: make the area click go to 電腦配位 (#458).

    Returns True once the page will route an area click to 電腦配位 (or it has
    no seat-mode buttons), False when that is not confirmed in time; the caller
    then skips this round's area click instead of landing on the seat map.
    """
    debug = util.create_debug_logger(config_dict or {})
    deadline = time.time() + CONST_KHAM_SEAT_MODE_TIMEOUT
    clicks = 0
    while True:
        mode = await _kham_read_seat_mode(tab)
        if mode in ('none', 'auto'):
            # Logged only when this call switched it: the area page is not
            # reloaded between 更新票數 rounds, so 'auto' repeats every round.
            if clicks:
                debug.log(f"[KHAM SEAT MODE] Switched 自行選位 -> 電腦配位 ({clicks} click(s))")
            return True
        if mode == 'manual':
            # Stage 5: click 電腦配位; its onclick sets buyC=2.
            try:
                el_btn = await tab.query_selector('#BUY_TYPE_2')
                if el_btn:
                    await el_btn.click()
                    clicks += 1
            except Exception as exc:
                debug.log(f"[KHAM SEAT MODE] Switch click failed: {exc}")
        # 'loading': the ready handler has not set buyC yet and will reset it
        # to 1, so a click now would be undone; wait for it instead.
        if time.time() >= deadline:
            debug.log(f"[KHAM SEAT MODE] Auto seat not confirmed (mode={mode}), skip area click this round")
            return False
        if await asyncio_sleep_with_pause_check(CONST_KHAM_SEAT_MODE_POLL, config_dict):
            return False

async def _handle_post_submit_dialog(tab, config_dict):
    """
    After clicking submit, wait for dialog, classify as success/error/none.
    Returns: "success", "error", or "none"
    - success: dialog contained cart-added message, closed it
    - error: dialog contained error message, closed it and cleared captcha
    - none: no dialog appeared within timeout
    """
    debug = util.create_debug_logger(config_dict)

    for i in range(10):  # 10 * 0.5s = 5s
        await tab.sleep(0.5)
        try:
            dialog_text = await tab.evaluate('''
                (function() {
                    // Only a VISIBLE dialog counts. jQuery UI keeps the wrapper
                    // in the DOM after close, with the previous message still
                    // inside it, so an existence check reads the last round's
                    // text and classifies a fresh submit on a stale reply.
                    // Verified 2026-09-21 on kham UTK0205: after clicking Ok the
                    // wrapper stays with display:none and #dialog-message still
                    // holds the old message.
                    var wrap = document.querySelector('div.ui-dialog');
                    if (!wrap || window.getComputedStyle(wrap).display === 'none') {
                        return null;
                    }
                    var el = wrap.querySelector('div#dialog-message.ui-dialog-content');
                    return el ? el.textContent : null;
                })();
            ''')

            if dialog_text is not None:
                is_success = _is_cart_success_message(dialog_text)

                el_btn = await tab.query_selector('div.ui-dialog-buttonset > button.ui-button')
                if el_btn:
                    await el_btn.click()
                    await tab.sleep(0.5)

                if is_success:
                    debug.log("[SUBMIT] Success dialog closed")
                    return "success"
                else:
                    debug.log(f"[SUBMIT] Error dialog closed: {dialog_text}")
                    await nodriver_kham_keyin_captcha_code(tab, "")
                    return "error"
        except Exception as e:
            if i == 9:
                debug.log(f"[SUBMIT] Dialog detection failed: {e}")

    debug.log("[SUBMIT] No dialog appeared within 5 seconds")
    return "none"

async def _kham_order_page_state(tab):
    """CONST_KHAM_ORDER_PAGE_JS as a dict, None when the page cannot be read."""
    try:
        state = await tab.evaluate(CONST_KHAM_ORDER_PAGE_JS)
    except Exception:
        return None
    return state if isinstance(state, dict) else None


async def _kham_leave_submit_to_user(tab, config_dict):
    """Stage 10: True when auto-submit is off and the caller must not order.

    Every add-to-cart in this module asks here first, once its button is there:
    pages still waiting for tickets must keep being watched. The page then
    belongs to the user (_kham_is_left_to_user), unless OCR has not answered
    the captcha yet: that is left for the next pass.
    """
    if config_dict["ocr_captcha"]["force_submit"]:
        return False
    state = await _kham_order_page_state(tab)
    if state is None or (state["unanswered"] and config_dict["ocr_captcha"]["enable"]):
        return True
    _state["manual_submit"] = state
    if _state.get("manual_submit_told") != state["page"]:
        _state["manual_submit_told"] = state["page"]
        print("[KHAM] Auto-submit is off. The page is filled in; please check it and submit by hand.")
        if config_dict["advanced"]["play_sound"]["ticket"]:
            play_sound_while_ordering(config_dict)
    return True


def _kham_is_captcha_by_hand(config_dict):
    """Stage 10: True when OCR and auto-submit are both off.

    Nothing will ever report the captcha as sent then, so a filled page goes to
    _kham_leave_submit_to_user without it.
    """
    return not config_dict["ocr_captcha"]["enable"] and not config_dict["ocr_captcha"]["force_submit"]


async def _kham_is_count_set(tab):
    """True when the page has a ticket count above 0, i.e. there is something to buy."""
    try:
        return await tab.evaluate(CONST_KHAM_COUNT_SET_JS) is True
    except Exception:
        return False


async def _kham_is_left_to_user(tab, config_dict):
    """Stage 3: True while a filled page waits for the user to submit it.

    Another pass would undo the user's changes. A reload or another page ends
    the wait; so does a new captcha image, whose old answer is cleared here.
    """
    held = _state.get("manual_submit")
    if not held:
        return False
    if not config_dict["ocr_captcha"]["force_submit"]:
        state = await _kham_order_page_state(tab)
        if state is None:
            return True
        if state["page"] == held["page"]:
            if state["image"] == held["image"]:
                return True
            await nodriver_kham_check_captcha_text_error(tab, config_dict)
            await nodriver_kham_keyin_captcha_code(tab, "")
    _state["manual_submit"] = None
    return False


async def _wait_for_url_change(tab, seconds):
    """Poll the cached URL until it differs from the current one."""
    start_url = tab.target.url
    for _ in range(seconds * 2):
        await tab.sleep(0.5)
        if tab.target.url != start_url:
            return True
    return False

async def _wait_after_cart_submit(tab, config_dict):
    """Give the site time to answer an add-to-cart click before the next round."""
    debug = util.create_debug_logger(config_dict)
    dialog_result = await _handle_post_submit_dialog(tab, config_dict)

    if dialog_result == "error":
        debug.log("[SUBMIT] Will retry with new captcha")
        await tab.sleep(2.0)
        return

    is_success = dialog_result == "success"
    if is_success:
        debug.log("[SUBMIT] Waiting for page transition after success...")
        await tab.sleep(1.0)

    if await _wait_for_url_change(tab, 30 if is_success else 5):
        debug.log(f"[SUBMIT] Page transitioned to {tab.target.url}")
    elif is_success:
        debug.log("[SUBMIT] CRITICAL: Success dialog but URL never changed after 30s")
        await tab.sleep(5.0)

async def nodriver_kham_check_captcha_text_error(tab, config_dict):
    """
    Check captcha error message dialog
    """
    debug = util.create_debug_logger(config_dict)
    is_reset_password_text = False

    try:
        el_message_text = await tab.evaluate('''
            (function() {
                const el = document.querySelector('div.ui-dialog > div#dialog-message.ui-dialog-content');
                return el ? el.textContent : null;
            })();
        ''')

        if el_message_text:
            debug.log("Dialog message:", el_message_text)

            if "驗證碼輸入錯誤" in el_message_text or "【驗證碼】輸入錯誤" in el_message_text:
                # Click OK button to dismiss dialog
                el_btn = await tab.query_selector('div.ui-dialog-buttonset > button.ui-button')
                if el_btn:
                    await el_btn.click()
                    is_reset_password_text = True

                # Clear captcha input and wait for re-input
                await nodriver_kham_keyin_captcha_code(tab, "")
    except Exception as exc:
        debug.log("Check captcha error exception:", exc)

    return is_reset_password_text

async def nodriver_kham_product(tab, domain_name, config_dict):
    """
    Product page processing - call date auto select
    """
    debug = util.create_debug_logger(config_dict)

    is_date_assign_by_bot = await nodriver_kham_date_auto_select(tab, domain_name, config_dict)

    if not is_date_assign_by_bot:
        # Click "not on sale now" dialog button if exists
        try:
            el_btn = await tab.query_selector('div.ui-dialog-buttonset > button.ui-button')
            if el_btn:
                await el_btn.click()
        except:
            pass

    return is_date_assign_by_bot

async def nodriver_kham_date_auto_select(tab, domain_name, config_dict):
    """
    Date auto selection with keyword matching and mode fallback
    Supports: kham.com.tw, ticket.com.tw, udnfunlife.com
    """
    debug = util.create_debug_logger(config_dict)

    # Wait for page to load
    await tab.sleep(0.6)

    auto_select_mode = config_dict["date_auto_select"]["mode"]
    date_keyword = config_dict["date_auto_select"]["date_keyword"].strip()
    auto_reload_coming_soon_page_enable = config_dict["tixcraft"]["auto_reload_coming_soon_page"]

    # Feature 003: Safe access for conditional fallback switch
    date_auto_fallback = config_dict.get('date_auto_fallback', False)

    debug.log("date_keyword:", date_keyword)
    debug.log("auto_reload_coming_soon_page_enable:", auto_reload_coming_soon_page_enable)

    # Get all date rows using query_selector_all (similar to TixCraft)
    selector = "table.eventTABLE > tbody > tr"
    if util.is_site_url(domain_name, 'ticket.com.tw'):
        selector = "div.description > table.table.table-striped.itable > tbody > tr"
    elif util.is_site_url(domain_name, 'udnfunlife.com'):
        selector = "div.yd_session-block"
    is_rwd = is_utk_rwd_url(domain_name)
    selectors = CONST_UTK_RWD_DATE_ROW_SELECTORS if is_rwd else (selector,)

    area_list = None
    try:
        for each_selector in selectors:
            area_list = await tab.query_selector_all(each_selector)
            if area_list:
                break
    except Exception as exc:
        debug.log(f"query_selector_all error: {exc}")

    # Format area list with keyword filtering
    formated_area_list = []
    formated_area_list_text = []

    if area_list and len(area_list) > 0:
        for row in area_list:
            try:
                row_html = await row.get_html()
                row_text = util.remove_html_tags(row_html)
                row_text = row_text.strip()
            except Exception as exc:
                debug.log(f"get_html error: {exc}")
                break

            if not row_text or util.reset_row_text_if_match_keyword_exclude(config_dict, row_text):
                continue

            # Filter: exclude disabled buttons
            # Issue #188: Allow "尚未開賣" (coming soon) buttons even with CSS disabled class
            if ' disabled">' in row_html:
                if '尚未開賣' not in row_html:
                    continue

            # RWD rows: 購買 opens the area page via location.href; the other
            # button kind, VipSellCheck(), is a member pre-sale (out of scope).
            if is_rwd:
                if 'location.href' in row_html:
                    formated_area_list.append(row)
                    formated_area_list_text.append(row_text)
                continue

            # Filter: check if button exists (for kham/ticket)
            if 'udnfunlife' not in domain_name:
                if '<button' in row_html:
                    # Issue #188: Support "尚未開賣" (coming soon) button for ERA TICKET
                    valid_button_texts = ['立即訂購', '點此購票', '尚未開賣']
                    if not any(text in row_html for text in valid_button_texts):
                        continue
                else:
                    continue  # No button, skip

            # Filter: check if tickets available (udn)
            if 'udnfunlife' in domain_name:
                if '前往購票' not in row_html:
                    continue

            # Filter: check price availability (for kham/ticket)
            if 'udnfunlife' not in domain_name:
                if '<td' in row_html:
                    disabled_marker = '<del>' if util.is_site_url(domain_name, 'ticket.com.tw') else '"lightblue"'
                    # Split by <td to get each column
                    td_array = row_html.split('<td')
                    if len(td_array) > 3:
                        # 4th td is the price column (date, location, price, order)
                        td_target = td_array[3]
                        # Split prices by Chinese comma
                        price_array = td_target.split('、')
                        is_all_price_disabled = True
                        for each_price in price_array:
                            if disabled_marker not in each_price:
                                is_all_price_disabled = False
                                break
                        if is_all_price_disabled:
                            debug.log(f"Skipping row: all prices are disabled")
                            continue

            formated_area_list.append(row)
            formated_area_list_text.append(row_text)

    if debug.enabled:
        debug.log(f"Valid date rows count: {len(formated_area_list)}")
        if formated_area_list and len(formated_area_list) > 0:
            # Clean up whitespace for display
            display_text = re.sub(r'\s+', ' ', formated_area_list_text[0]).strip()
            debug.log(f"First row text sample: {display_text[:80]}")

    # Apply keyword matching (similar to TixCraft)
    matched_blocks = None
    if formated_area_list and len(formated_area_list) > 0:
        if len(date_keyword) == 0:
            matched_blocks = formated_area_list
            debug.log(f"No keyword specified, using all {len(matched_blocks)} rows")
        else:
            matched_index = find_row_by_keyword(
                date_keyword, formated_area_list_text, debug, "[KHAM DATE KEYWORD]")
            matched_blocks = [] if matched_index is None else [formated_area_list[matched_index]]

            if debug.enabled:
                if matched_blocks:
                    debug.log("After keyword match, found count:", len(matched_blocks))
                else:
                    debug.log("No matches found for keyword:", date_keyword)
    else:
        debug.log("No valid date rows found")

    # Feature 003: Conditional fallback based on date_auto_fallback switch
    if matched_blocks is not None and len(matched_blocks) == 0 and len(date_keyword) > 0:
        if formated_area_list and len(formated_area_list) > 0:
            if date_auto_fallback:
                # Fallback enabled - use auto_select_mode
                debug.log(f"[KHAM DATE FALLBACK] date_auto_fallback=true, triggering auto fallback")
                debug.log(f"[KHAM DATE FALLBACK] Selecting available date based on date_select_order='{auto_select_mode}'")
                matched_blocks = formated_area_list
            else:
                # Fallback disabled - strict mode (no selection, will reload)
                debug.log(f"[KHAM DATE FALLBACK] date_auto_fallback=false, fallback is disabled")
                debug.log(f"[KHAM DATE SELECT] No date selected, will reload page and retry")
                return False  # Return False to trigger reload logic in caller

    # Handle case when formated_area_list is empty or None (all options excluded)
    if formated_area_list is None or len(formated_area_list) == 0:
        debug.log(f"[KHAM DATE FALLBACK] No available options after exclusion")
        return False

    # Get target date using mode
    target_row = util.get_target_item_from_matched_list(matched_blocks, auto_select_mode)

    if debug.enabled:
        if target_row:
            # Get text for debug
            try:
                target_row_html = await target_row.get_html()
                target_row_text = util.remove_html_tags(target_row_html)
                # Clean up whitespace for display
                display_row_text = re.sub(r'\s+', ' ', target_row_text).strip()
                debug.log(f"Target row selected (mode: {auto_select_mode}): {display_row_text[:80]}")
            except:
                debug.log(f"Target row selected (mode: {auto_select_mode})")
        else:
            debug.log(f"No target row selected from {len(matched_blocks) if matched_blocks else 0} matched blocks")

    is_date_assign_by_bot = False
    is_coming_soon = False

    if target_row:
        # Issue #188: Check if target is "coming soon" button before clicking
        try:
            target_row_html = await target_row.get_html()
            if '尚未開賣' in target_row_html:
                is_coming_soon = True
                debug.log("[TICKET.COM] Coming soon button detected, skip clicking")
        except:
            pass

        if not is_coming_soon:
            # Click the button in target row (similar to TixCraft)
            try:
                button_selector = 'button'
                if util.is_site_url(domain_name, 'udnfunlife.com'):
                    button_selector = 'div.goNext'

                btn = await target_row.query_selector(button_selector)
                if btn and is_rwd:
                    # The full RWD list sits in a hidden popup, where
                    # Element.click() finds no position; the onclick runs anyway.
                    await btn.apply('(el) => el.click()')
                    is_date_assign_by_bot = True
                    debug.log("Date buy button clicked successfully")
                elif btn:
                    await btn.click()
                    is_date_assign_by_bot = True
                    debug.log("Date buy button clicked successfully")
            except Exception as exc:
                debug.log(f"Click button error: {exc}")

    # Auto reload if: no target found OR target is coming soon button
    if not is_date_assign_by_bot and auto_reload_coming_soon_page_enable:
        if ((is_coming_soon or not formated_area_list)
                and is_page_reload_enabled(config_dict, debug, "KHAM DATE")):
            try:
                if debug.enabled:
                    if is_coming_soon:
                        debug.log("[TICKET.COM] Waiting for sale time, will reload after delay...")
                    else:
                        debug.log("Date list empty, will auto reload after delay...")

                # Wait before reload (use config interval)
                await tab.sleep(util.get_reload_interval(config_dict))

                await tab.reload()
                await tab.sleep(0.5)  # Wait for page to start loading

                debug.log("Page reloaded, waiting for content...")
            except Exception as exc:
                debug.log("Auto reload exception:", exc)

    return is_date_assign_by_bot

async def nodriver_kham_keyin_captcha_code(tab, answer="", auto_submit=False):
    """
    Input captcha code manually or auto-submit
    """
    is_verifyCode_editing = False

    # Find captcha input with multiple selectors
    form_verifyCode = None
    selectors = [
        'input#CHK',
        '#ctl00_ContentPlaceHolder1_CHK',
        'input[value="驗證碼"]',
        'input[placeholder="驗證碼"]',
        'input[placeholder="請輸入圖片上符號"]',
        'input[type="text"][maxlength="4"]'
    ]

    for selector in selectors:
        try:
            form_verifyCode = await tab.query_selector(selector)
            if form_verifyCode:
                break
        except:
            continue

    is_start_to_input_answer = False
    if form_verifyCode:
        if len(answer) > 0:
            # Check current input value
            try:
                inputed_value = await tab.evaluate(f'''
                    (function() {{
                        const input = document.querySelector('{selectors[0]}') ||
                                    document.querySelector('{selectors[1]}') ||
                                    document.querySelector('{selectors[2]}') ||
                                    document.querySelector('{selectors[3]}') ||
                                    document.querySelector('{selectors[4]}') ||
                                    document.querySelector('{selectors[5]}');
                        return input ? input.value : null;
                    }})();
                ''')

                if inputed_value is None:
                    inputed_value = ""

                # Clear if placeholder text
                if inputed_value == "驗證碼":
                    try:
                        await form_verifyCode.apply('function(el) { el.value = ""; }')
                    except:
                        pass
                else:
                    if len(inputed_value) > 0:
                        print("Captcha text already inputed:", inputed_value, "target answer:", answer)
                        is_verifyCode_editing = True
                    else:
                        is_start_to_input_answer = True
            except Exception as exc:
                print("Check verify code value fail:", exc)
        else:
            # Clear input
            try:
                await form_verifyCode.apply('function(el) { el.value = ""; }')
            except:
                pass

    if is_start_to_input_answer:
        try:
            await form_verifyCode.click()
            await form_verifyCode.apply('function(el) { el.value = ""; }')
            await form_verifyCode.send_keys(answer)
        except Exception as exc:
            print("Send keys OCR answer fail:", answer, exc)

    # Auto submit if enabled (for away_from_keyboard mode)
    if auto_submit:
        try:
            # Find and click submit button using NoDriver CDP
            # Year Ticket (ticket.com.tw): AddShopingCart button
            print("[AUTO SUBMIT] Searching for submit button...")
            submit_button = await tab.query_selector('input[id$="AddShopingCart"]')

            if submit_button:
                print("[AUTO SUBMIT] Submit button found, checking if enabled...")
                # Check if button is enabled
                is_enabled = await submit_button.apply('function(el) { return !el.disabled; }')

                if is_enabled:
                    print("[AUTO SUBMIT] Button enabled, scrolling into view...")
                    # Scroll button into view first (important for CDP click)
                    try:
                        await submit_button.scroll_into_view()
                        await tab.sleep(0.3)
                    except:
                        pass

                    print("[AUTO SUBMIT] Clicking submit button using CDP native click...")
                    # Use NoDriver CDP native click
                    await submit_button.click()
                    print("[AUTO SUBMIT] Submit button clicked successfully!")
                else:
                    print("[AUTO SUBMIT] Submit button is disabled")
            else:
                print("[AUTO SUBMIT] Submit button not found (selector: input[id$=\"AddShopingCart\"])")
        except Exception as exc:
            print(f"[AUTO SUBMIT] Error: {exc}")
            import traceback
            traceback.print_exc()

    return is_verifyCode_editing

async def nodriver_kham_area_auto_select(tab, domain_name, config_dict, area_keyword_item,
                                         allow_fallback=True):
    """
    Area/ticket type auto selection with table and dropdown support

    allow_fallback=False keeps a missed keyword from falling back to any row,
    so a caller trying several keywords can defer the fallback to the last one.
    """
    # 函數開始時檢查暫停
    if await check_and_handle_pause(config_dict):
        return False, False, False

    debug = util.create_debug_logger(config_dict)
    auto_select_mode = config_dict["area_auto_select"]["mode"]

    # Feature 003: Safe access for conditional fallback switch
    area_auto_fallback = config_dict.get('area_auto_fallback', False) and allow_fallback
    # Fallback is on in settings but held for a later keyword: a miss here just
    # moves on to the next keyword, with no reload.
    fallback_deferred = config_dict.get('area_auto_fallback', False) and not allow_fallback

    # NOTE: area_keyword_item is already a SINGLE keyword string: the caller
    # nodriver_kham_performance splits area_keyword with util.parse_keyword_string_to_array
    # and passes each keyword individually to this function.
    # Therefore, we should NOT split by comma again here - just clean the quotes
    if area_keyword_item and len(area_keyword_item) > 0:
        try:
            area_keyword_clean = area_keyword_item.strip()
            if area_keyword_clean.startswith('"') and area_keyword_clean.endswith('"'):
                area_keyword_clean = area_keyword_clean[1:-1]

            # Use the cleaned keyword directly (no comma split)
            area_keyword_item = area_keyword_clean
        except Exception as e:
            debug.log(f"[KHAM AREA] Keyword parse error: {e}")

    is_price_assign_by_bot = False
    is_need_refresh = False
    is_keyword_matched = False  # Track whether keyword actually matched (vs fallback)

    # Try dropdown mode first using CDP DOM operations
    # Supports both ibon (id="PRICE") and ticket.com.tw (id="ctl00_ContentPlaceHolder1_PRICE")
    price_select = None
    try:
        # Try standard id="PRICE" first (ibon)
        price_select = await tab.query_selector('select#PRICE')
        if not price_select:
            # Try ticket.com.tw selector
            selects = await tab.query_selector_all('select[id$="_PRICE"]')
            if selects and len(selects) > 0:
                price_select = selects[0]
    except Exception as exc:
        debug.log(f"Error finding PRICE select: {exc}")

    # Handle dropdown mode using CDP
    if price_select:
        try:
            # Get all option elements using CDP
            option_elements = await price_select.query_selector_all('option:not([value="-1"])')

            debug.log(f"Found dropdown with {len(option_elements)} options")

            # Extract option data using CDP
            options_data = []
            for i, opt_elem in enumerate(option_elements):
                try:
                    # Get text content
                    opt_text = await opt_elem.get_html()
                    opt_text = util.remove_html_tags(opt_text).strip()

                    # Get value attribute using JavaScript (more reliable)
                    opt_value = await opt_elem.apply('function(el) { return el.value; }')

                    # Check if disabled
                    is_disabled = await opt_elem.apply('function(el) { return el.disabled; }')

                    if opt_text and not is_disabled:
                        options_data.append({
                            'index': i,
                            'text': opt_text,
                            'value': opt_value,
                            'element': opt_elem
                        })
                except Exception as exc:
                    debug.log(f"Error processing option {i}: {exc}")

            # Feature 003: Filter by keyword with early return pattern
            matched_options = []
            available_options = []  # Track all non-excluded options for fallback

            for opt in options_data:
                option_text = opt['text']

                # Apply exclude keyword filter first
                if util.reset_row_text_if_match_keyword_exclude(config_dict, option_text):
                    debug.log(f"[KHAM AREA] Option excluded: '{option_text}'")
                    continue

                # Track available options for fallback
                available_options.append(opt)

                # Apply positive keyword matching with early return
                if len(area_keyword_item) > 0:
                    area_keyword_array = area_keyword_item.split(' ')
                    row_text = util.format_keyword_string(option_text)
                    is_match = True
                    for keyword in area_keyword_array:
                        formatted_keyword = util.format_keyword_string(keyword)
                        if formatted_keyword not in row_text:
                            is_match = False
                            break
                    if is_match:
                        # EARLY RETURN: First match found
                        matched_options.append(opt)
                        is_keyword_matched = True  # True keyword match (not fallback)
                        debug.log(f"[KHAM AREA KEYWORD] Keyword matched (dropdown): '{option_text}'")
                        break  # Stop checking further options
                else:
                    # No positive keyword - match all (except excluded)
                    matched_options.append(opt)
                    debug.log(f"[KHAM AREA SELECT] No keyword filter (dropdown): '{option_text}'")

            # Feature 003: Conditional fallback logic
            if len(matched_options) == 0 and len(area_keyword_item) > 0:
                if len(available_options) > 0:
                    if area_auto_fallback:
                        # Fallback enabled - use auto_select_mode
                        debug.log(f"[KHAM AREA FALLBACK] area_auto_fallback=true, triggering auto fallback (dropdown)")
                        debug.log(f"[KHAM AREA FALLBACK] Selecting from {len(available_options)} available options using mode='{auto_select_mode}'")
                        matched_options = available_options
                    elif fallback_deferred:
                        debug.log(f"[KHAM AREA FALLBACK] No match for '{area_keyword_item}', fallback deferred to the last keyword (dropdown)")
                        return False, False, False
                    else:
                        # Fallback disabled - strict mode (no selection, will reload)
                        debug.log(f"[KHAM AREA FALLBACK] area_auto_fallback=false, fallback is disabled (dropdown)")
                        debug.log(f"[KHAM AREA SELECT] No area selected, will reload page and retry")
                        return False, False, False  # Return to trigger reload logic
                else:
                    # No available options (all excluded)
                    debug.log(f"[KHAM AREA FALLBACK] No available options after exclusion (dropdown)")
                    return False, False, False

            # Select target option by simulating user interaction
            if matched_options:
                # Honour area_auto_select.mode, as the table branch does.
                target_option = util.get_target_item_from_matched_list(matched_options, auto_select_mode)
                target_value = target_option['value']
                target_text = target_option['text']

                debug.log(f"Selecting option: {target_text} (value: {target_value})")

                # Step 1: Click Bootstrap Select button using CDP + JavaScript
                try:
                    # First, check if Bootstrap Select button exists
                    bs_button = await tab.query_selector('button.dropdown-toggle[data-id$="_PRICE"]')

                    if bs_button:
                        debug.log("Found Bootstrap Select button, clicking to open dropdown...")

                        # Use JavaScript to click the button (avoid CDP click error)
                        await tab.evaluate('''
                            (function() {
                                const button = document.querySelector('button.dropdown-toggle[data-id$="_PRICE"]');
                                if (button) {
                                    button.click();
                                }
                            })();
                        ''')

                        # Wait for dropdown to open
                        await tab.sleep(0.5)

                        debug.log(f"Dropdown opened, looking for option: {target_text}")

                        # Step 2: Use CDP to find all <a> elements in the dropdown
                        menu_items = await tab.query_selector_all('ul.dropdown-menu.inner li[data-original-index] a')

                        debug.log(f"Found {len(menu_items)} menu items via CDP")

                        # Check each menu item
                        click_success = False
                        for link in menu_items:
                            try:
                                # Get the text from span.text using CDP
                                text_span = await link.query_selector('span.text')
                                if text_span:
                                    # Get text content
                                    span_html = await text_span.get_html()
                                    option_text = util.remove_html_tags(span_html).strip()

                                    debug.log(f"  Checking option: '{option_text}'")

                                    if option_text == target_text:
                                        debug.log(f"  Match found! Clicking...")

                                        # Use JavaScript to click the link (avoid CDP click error)
                                        await link.apply('function(el) { el.click(); }')
                                        click_success = True
                                        break
                            except Exception as exc:
                                debug.log(f"  Error checking menu item: {exc}")

                        if click_success:
                            is_price_assign_by_bot = True
                            debug.log(f"Successfully clicked Bootstrap Select option: {target_text}")
                        else:
                            debug.log(f"Failed to find/click option: {target_text}")

                    else:
                        # No Bootstrap Select button found, try direct select value setting
                        debug.log("Bootstrap Select button not found, using direct value setting...")

                        # Use CDP to directly set select value (avoid parameter serialization)
                        select_result = False
                        try:
                            select_elem = await tab.query_selector('select#PRICE, select[id$="_PRICE"]')
                            if select_elem:
                                # Set value directly using CDP
                                await select_elem.apply(f'function(el) {{ el.value = {json.dumps(target_value)}; }}')
                                # Trigger change event
                                await tab.evaluate('''
                                    (function() {
                                        const select = document.querySelector('select#PRICE, select[id$="_PRICE"]');
                                        if (select) {
                                            select.dispatchEvent(new Event('change', { bubbles: true }));
                                        }
                                    })();
                                ''')
                                select_result = True
                        except Exception as fallback_exc:
                            debug.log(f"Direct select value setting error: {fallback_exc}")

                        is_price_assign_by_bot = select_result

                except Exception as exc:
                    debug.log(f"Bootstrap Select interaction error: {exc}")

        except Exception as exc:
            debug.log(f"Dropdown processing error: {exc}")

    else:
        # Handle table mode - use DOM element operations (similar to date_auto_select)

        # Determine selector
        selector = "table#salesTable > tbody > tr[class='status_tr']"
        if util.is_site_url(domain_name, 'ticket.com.tw'):
            selector = "li.main"
        elif 'udnfunlife' in domain_name:
            # UDN UTK0204: table.status > tr.status_tr (verified via MCP)
            # Soldout items have class="status_tr Soldout"
            selector = "table.status > tbody > tr.status_tr"
        elif is_utk_rwd_url(domain_name):
            # Columns by data-title (票區/票價/空位); a sold-out row reads 售完
            selector = CONST_UTK_RWD_AREA_ROW_SELECTOR

        # Get all area rows using query_selector_all
        area_list = None
        try:
            area_list = await tab.query_selector_all(selector)
        except Exception as exc:
            debug.log(f"query_selector_all error: {exc}")

        # Format area list with filtering
        formated_area_list = []
        formated_area_list_text = []

        if area_list and len(area_list) > 0:
            for row in area_list:
                try:
                    row_html = await row.get_html()
                    row_text = util.remove_html_tags(row_html)
                    row_text = row_text.strip()
                except Exception as exc:
                    debug.log(f"get_html error: {exc}")
                    break

                if not row_text:
                    continue

                # Filter: check if sold out
                if '售完' in row_text or ' Soldout' in row_html:
                    continue

                # Filter: udn specific check
                if 'udnfunlife' in domain_name:
                    if 'style="color:gray;border:solid 1px gray;cursor:default"' in row_html:
                        continue
                    # The cell only reads 熱賣中; the count is in a hidden input.
                    remaining = _parse_udn_remaining(row_html)
                    if remaining is not None and remaining < config_dict["ticket_number"]:
                        debug.log(f"[UDN AREA] Only {remaining} left, skipped: {' '.join(row_text.split())[:40]}")
                        continue

                formated_area_list.append(row)
                formated_area_list_text.append(row_text)

        if debug.enabled:
            debug.log(f"Valid area rows count: {len(formated_area_list)}")
            if formated_area_list and len(formated_area_list) > 0:
                # Clean up whitespace for display
                import re
                display_text = re.sub(r'\s+', ' ', formated_area_list_text[0]).strip()
                debug.log(f"First row text sample: {display_text[:60]}")

        # Apply keyword matching
        matched_blocks = None
        if formated_area_list and len(formated_area_list) > 0:
            # Apply exclude keywords first
            filtered_rows = []
            filtered_rows_text = []
            for i, row_text in enumerate(formated_area_list_text):
                if not util.reset_row_text_if_match_keyword_exclude(config_dict, row_text):
                    filtered_rows.append(formated_area_list[i])
                    filtered_rows_text.append(row_text)

            # Check ticket number availability
            final_rows = []
            final_rows_text = []
            ticket_number = config_dict["ticket_number"]
            for i, row_text in enumerate(filtered_rows_text):
                if 'udnfunlife' not in domain_name:
                    if ticket_number > 1:
                        remaining = _parse_remaining_seats(row_text)
                        if remaining is not None and remaining < ticket_number:
                            continue
                final_rows.append(filtered_rows[i])
                final_rows_text.append(row_text)

            # Feature 003: Match by keyword with early return pattern
            matched_blocks = []
            if len(area_keyword_item) > 0:
                # Use keyword matching on text, but keep DOM elements
                area_keyword_array = area_keyword_item.split(' ')
                area_found = False

                for i, row_text in enumerate(final_rows_text):
                    formatted_row_text = util.format_keyword_string(row_text)
                    is_match = True
                    for keyword in area_keyword_array:
                        formatted_keyword = util.format_keyword_string(keyword)
                        if formatted_keyword not in formatted_row_text:
                            is_match = False
                            break
                    if is_match:
                        # EARLY RETURN: First match found
                        matched_blocks.append(final_rows[i])
                        area_found = True
                        is_keyword_matched = True  # True keyword match (not fallback)
                        if debug.enabled:
                            # Clean up whitespace for display
                            import re
                            display_row_text = re.sub(r'\s+', ' ', row_text).strip()
                            debug.log(f"[KHAM AREA KEYWORD] Keyword matched (table): {display_row_text[:60]}")
                        break  # Stop checking further rows

                # All keywords failed log
                if not area_found:
                    debug.log(f"[KHAM AREA KEYWORD] All keywords failed to match (table)")
            else:
                # No keyword filter - use all available rows
                matched_blocks = final_rows
                debug.log(f"[KHAM AREA SELECT] No keyword filter (table): using {len(final_rows)} available rows")

            if matched_blocks:
                debug.log("Matched area blocks:", len(matched_blocks))

            # Feature 003: Conditional fallback logic (Table Mode)
            if len(matched_blocks) == 0 and len(area_keyword_item) > 0:
                if len(final_rows) > 0:
                    if area_auto_fallback:
                        # Fallback enabled - use auto_select_mode
                        debug.log(f"[KHAM AREA FALLBACK] area_auto_fallback=true, triggering auto fallback (table)")
                        debug.log(f"[KHAM AREA FALLBACK] Selecting from {len(final_rows)} available rows using mode='{auto_select_mode}'")
                        matched_blocks = final_rows
                    elif fallback_deferred:
                        debug.log(f"[KHAM AREA FALLBACK] No match for '{area_keyword_item}', fallback deferred to the last keyword (table)")
                        return False, False, False
                    else:
                        # Fallback disabled - strict mode (no selection, will reload)
                        debug.log(f"[KHAM AREA FALLBACK] area_auto_fallback=false, fallback is disabled (table)")
                        debug.log(f"[KHAM AREA SELECT] No area selected, will reload page and retry")
                        return False, False, False  # Return to trigger reload logic
                else:
                    # No available rows (all filtered out or sold out)
                    debug.log(f"[KHAM AREA FALLBACK] No available rows after filtering (table)")
                    return False, False, False

        # Get target and click
        target_row = util.get_target_item_from_matched_list(matched_blocks, auto_select_mode)

        if debug.enabled:
            if target_row:
                debug.log(f"Target area row selected (mode: {auto_select_mode})")
            else:
                debug.log(f"No target area row selected from {len(matched_blocks) if matched_blocks else 0} matched blocks")

        if target_row:
            # Click target row directly
            # For Kham, the entire row is clickable
            try:
                debug.log(f"Clicking target area row...")
                await target_row.click()
                is_price_assign_by_bot = True
                debug.log("Area row clicked successfully")
            except Exception as exc:
                debug.log(f"Click area row error: {exc}")
        else:
            is_need_refresh = True

    return is_need_refresh, is_price_assign_by_bot, is_keyword_matched

CONST_KHAM_CAPTCHA_REFRESH_JS = '''
    (() => {
        const img = document.querySelector('#chk_pic');
        if (!img) return 'no_image';
        // RWD pages ship a captcha widget with its own refresh (and loading mask).
        if (typeof $ === 'function' && typeof $(img).captchaInstance === 'function') {
            try { $(img).captchaInstance().refresh(); return 'widget'; } catch (e) {}
        }
        // Rebuild from the page's own URL: the TYPE must stay exactly as served
        // (e.g. UTK0201_001), which a truncated model name would not.
        const base = img.getAttribute('data-captcha-url') || img.src.split('&ts=')[0];
        img.src = base + (base.indexOf('?') >= 0 ? '&' : '?') + 'ts=' + Date.now();
        return 'src';
    })()
'''


async def nodriver_kham_refresh_captcha(tab, config_dict):
    """Ask the page for a new captcha image; returns how it was refreshed."""
    debug = util.create_debug_logger(config_dict)
    try:
        method = await tab.evaluate(CONST_KHAM_CAPTCHA_REFRESH_JS)
        debug.log(f"[KHAM OCR] Captcha refreshed via {method}")
        await tab.sleep(0.3)
        return method
    except Exception as exc:
        debug.log(f"[KHAM OCR] Captcha refresh failed: {exc}")
        return None


async def nodriver_kham_auto_ocr(tab, config_dict, ocr, away_from_keyboard_enable, previous_answer, model_name):
    """
    Auto OCR captcha recognition
    """
    debug = util.create_debug_logger(config_dict)

    debug.log("Starting Kham OCR processing...")
    debug.log("away_from_keyboard_enable:", away_from_keyboard_enable)
    debug.log("previous_answer:", previous_answer)

    is_need_redo_ocr = False
    is_form_submitted = False

    ocr_answer = None
    if ocr:
        import time
        ocr_start_time = time.time()

        # Get captcha image using DOMSnapshot (shared with ibon)
        img_base64 = await nodriver_get_captcha_image_from_dom_snapshot(tab, config_dict)

        if img_base64:
            try:
                ocr_answer = ocr.classification(img_base64)
            except Exception as exc:
                debug.log("OCR classification error:", exc)

        ocr_done_time = time.time()
        ocr_elapsed_time = ocr_done_time - ocr_start_time
        debug.log(f"OCR elapsed time: {ocr_elapsed_time:.3f}s")
    else:
        debug.log("[KHAM OCR] OCR engine is None")

    if ocr_answer:
        ocr_answer = ocr_answer.strip()
        if is_utk_rwd_url(tab.target.url):
            # UTK RWD captcha is uppercase; the builtin fallback model answers in lowercase (issue #446).
            ocr_answer = ocr_answer.upper()
        debug.log(f"[KHAM OCR] OCR answer: {ocr_answer}")

        if len(ocr_answer) == 4:
            # Valid 4-character answer
            previous_answer = ocr_answer  # Update previous_answer to mark as sent
            who_care_var = await nodriver_kham_keyin_captcha_code(tab, answer=ocr_answer, auto_submit=away_from_keyboard_enable)
        else:
            # Invalid length: ask for a new image either way. Without it the
            # next pass re-reads the same image and gets the same wrong answer
            # forever (seen on UTK0201_001, a 5-char read of a 4-char captcha).
            await nodriver_kham_refresh_captcha(tab, config_dict)
            if not away_from_keyboard_enable:
                await nodriver_kham_keyin_captcha_code(tab, "")
            else:
                is_need_redo_ocr = True
                if previous_answer != ocr_answer:
                    previous_answer = ocr_answer
    else:
        debug.log(f"[KHAM OCR] OCR answer is None, previous_answer: {previous_answer}")
        if previous_answer is None:
            await nodriver_kham_keyin_captcha_code(tab, "")
        else:
            is_need_redo_ocr = True

    return is_need_redo_ocr, previous_answer, is_form_submitted

async def nodriver_kham_captcha(tab, config_dict, ocr, model_name):
    """
    Captcha main control with retry logic
    """
    # 函數開始時檢查暫停
    if await check_and_handle_pause(config_dict):
        return False

    away_from_keyboard_enable = config_dict["ocr_captcha"]["force_submit"]
    if not config_dict["ocr_captcha"]["enable"]:
        away_from_keyboard_enable = False

    # PS: need 'auto assign seat' feature to enable away_from_keyboard
    away_from_keyboard_enable = False

    is_captcha_sent = False
    previous_answer = None
    last_url = tab.target.url

    for redo_ocr in range(999):
        is_need_redo_ocr, previous_answer, is_form_submitted = await nodriver_kham_auto_ocr(
            tab, config_dict, ocr, away_from_keyboard_enable, previous_answer, model_name
        )

        # If captcha found and processed, set flag to True
        if previous_answer is not None:
            is_captcha_sent = True

        if is_form_submitted:
            break

        if not away_from_keyboard_enable:
            break

        if not is_need_redo_ocr:
            break

        current_url = tab.target.url
        if current_url != last_url:
            break

    return is_captcha_sent

async def nodriver_kham_performance(tab, config_dict, ocr, domain_name, model_name):
    """
    Performance page processing - integrate area selection, captcha, and ticket number
    """
    debug = util.create_debug_logger(config_dict)

    is_price_assign_by_bot = False
    is_captcha_sent = False

    area_keyword = config_dict["area_auto_select"]["area_keyword"].strip()

    debug.log("area_keyword:", area_keyword)

    is_need_refresh = False

    # Record the URL before area selection. Clicking a kham/ticket area row fires
    # top.location.href to the next page, and we use this baseline below to detect
    # that navigation.
    pre_select_url = tab.target.url

    if len(area_keyword) > 0:
        # Parse JSON array keyword
        area_keyword_array = util.parse_keyword_string_to_array(area_keyword)

        # Feature 003: Enhanced fallback logic with early return
        for keyword_index, area_keyword_item in enumerate(area_keyword_array):
            is_last_keyword = (keyword_index == len(area_keyword_array) - 1)

            # Fallback only on the last keyword: a fallback clicks a row and
            # the loop stops (Case 3), so allowing it earlier would pick any
            # area before the later keywords were ever tried.
            is_need_refresh, is_price_assign_by_bot, is_keyword_matched = await nodriver_kham_area_auto_select(
                tab, domain_name, config_dict, area_keyword_item,
                allow_fallback=is_last_keyword
            )

            # Case 1: True keyword match - stop trying
            if is_keyword_matched:
                debug.log(f"[KHAM PERFORMANCE] Keyword matched: '{area_keyword_item}'")
                break

            # Case 2: Strict mode (area_auto_fallback=false) - only stop if last keyword
            # is_need_refresh=False, is_price_assign_by_bot=False, is_keyword_matched=False
            if not is_need_refresh and not is_price_assign_by_bot:
                if is_last_keyword:
                    # Last keyword failed in strict mode - trigger reload and retry
                    is_need_refresh = True
                    debug.log(f"[KHAM PERFORMANCE] All keywords exhausted, strict mode stops")
                    debug.log(f"[KHAM PERFORMANCE] Will reload page and retry")
                    break
                else:
                    # Not last keyword - continue trying
                    debug.log(f"[KHAM PERFORMANCE] Keyword #{keyword_index + 1} not matched, trying next...")
                    continue

            # Case 3: Fallback selection - the row is clicked and the page is
            # navigating, so stop: later keywords would read the torn-down DOM
            # as zero rows and trigger a reload of a page already left.
            # is_price_assign_by_bot=True, is_keyword_matched=False
            if is_price_assign_by_bot and not is_keyword_matched:
                debug.log(f"[KHAM PERFORMANCE] Fallback selection for "
                          f"'{area_keyword_item}', stopping")
                break

            # Case 4: Refresh needed - continue trying next keyword
            # is_need_refresh=True (other scenarios)
            if is_need_refresh:
                debug.log(f"[KHAM PERFORMANCE] Need refresh for keyword: {area_keyword_item}")
                # Continue to next keyword
    else:
        # Empty keyword - match all
        is_need_refresh, is_price_assign_by_bot, is_keyword_matched = await nodriver_kham_area_auto_select(
            tab, domain_name, config_dict, ""
        )

    if is_need_refresh:
        debug.log("is_need_refresh:", is_need_refresh)
        if not is_page_reload_enabled(config_dict, debug, "KHAM AREA"):
            return is_price_assign_by_bot, False
        # #457: refresh the counts in place when the page offers 更新票數.
        if await _kham_refresh_area_counts(tab, config_dict):
            return is_price_assign_by_bot, False
        # Stage 5: area sold out / keyword not matched -> reload and retry.
        try:
            await tab.reload()
        except Exception as exc:
            debug.log("Area reload exception:", exc)
        # Wait AFTER the reload: a DOM read before the new document parses sees
        # zero area rows and reloads forever. The same wait throttles the refresh
        # rate (#322); the settle floor covers an interval shorter than it.
        reload_interval = util.get_reload_interval(config_dict)
        await tab.sleep(max(reload_interval, CONST_KHAM_RELOAD_SETTLE))
        # The page is reloading and the current DOM is stale, so skip the
        # captcha/submit attempt this round. Returning is_captcha_sent=False
        # makes the caller skip the add-to-cart submit (avoids the wasted
        # OCR + "Add shopping cart button not found" churn on a sold-out page).
        return is_price_assign_by_bot, False

    # Stage 5: for kham/ticket, clicking an area row fires top.location.href to
    # UTK0205 (seat map) or UTK0202 (ticket-number page). When that navigation
    # happens, hand off to the main loop's dedicated handler instead of running
    # captcha + add-to-cart here -- submitting before seat selection raises a
    # "please choose a seat" error and wastes an OCR + submit + retry round.
    # UDN keeps its seat map on the same UTK0204 page (no navigation) and skips
    # captcha entirely, so it is excluded and its flow stays unchanged.
    if is_price_assign_by_bot and 'udnfunlife' not in domain_name:
        for _ in range(6):  # up to ~3s; exits as soon as the navigation is seen
            if tab.target.url != pre_select_url:
                debug.log("[KHAM PERFORMANCE] Area click navigated to next page; handing off to main loop")
                return is_price_assign_by_bot, False
            await tab.sleep(0.5)

    # udn uses reCaptcha, skip for now. An RWD area page has no order captcha
    # (it sits on the seat/amount page); its #MASTER_CHK belongs to the login popup.
    if 'udnfunlife' not in domain_name and not is_utk_rwd_url(domain_name):
        is_captcha_sent = await nodriver_kham_captcha(tab, config_dict, ocr, model_name)

    return is_price_assign_by_bot, is_captcha_sent

async def nodriver_kham_main(tab, url, config_dict, ocr):
    """
    Main control flow for Kham platform with URL routing
    """
    # 函數開始時檢查暫停
    if await check_and_handle_pause(config_dict):
        return False
    if not _state:
        _state.update({
            "is_popup_checkout": False,
            "played_sound_order": False,
            "shown_checkout_message": False,
            "udn_quick_buy_submitted": "",
        })
    await _kham_register_alert_handler(tab, config_dict)

    # 中職 RWD sites: every page-type check below reads the kham-layout URL;
    # raw_url stays the address to show or open.
    raw_url = url
    is_rwd = is_utk_rwd_url(url)
    url = normalize_utk_rwd_url(url)
    domain_name = url.split('/')[2]
    debug = util.create_debug_logger(config_dict)

    if CONST_KHAM_CHECKOUT_PATH not in url.lower():
        # Left checkout: the next order alerts again.
        _state["played_sound_order"] = False
        _state["shown_checkout_message"] = False
        _state["is_popup_checkout"] = False

    if is_rwd and await nodriver_utk_rwd_ensure_login(tab, url, config_dict, ocr):
        return tab

    # Home page handling
    home_url_list = [
        'https://kham.com.tw/',
        'https://kham.com.tw/application/utk01/utk0101_.aspx',
        'https://kham.com.tw/application/utk01/utk0101_03.aspx',
        'https://ticket.com.tw/application/utk01/utk0101_.aspx',
        'https://tickets.udnfunlife.com/application/utk01/utk0101_.aspx'
    ]
    if is_rwd:
        home_url_list.append(normalize_utk_rwd_url(f"https://{domain_name}/").lower())

    for each_url in home_url_list:
        if each_url == url.lower():
            # Clean popup banners
            try:
                await tab.evaluate('''
                    (function() {
                        const popup = document.querySelector('.popoutBG');
                        if (popup) popup.remove();
                    })();
                ''')
            except:
                pass

            # For UDN login page: execute login first, then redirect after login completes
            # This prevents the infinite redirect loop between login page and event page
            if util.is_site_url(url, 'udnfunlife.com'):
                if len(config_dict["accounts"]["udn_account"]) > 4:
                    if not await nodriver_udn_login(tab, config_dict, ocr):
                        # DON'T redirect yet; the next pass checks the login again
                        return tab
                    debug.log("[UDN LOGIN] Logged in, proceeding to redirect...")

            # Redirect to target page after login
            config_homepage = config_dict["homepage"]

            # Check if config_homepage is also a home page URL (skip redirect to avoid loop).
            # An RWD homepage is compared in the kham layout, as url is.
            config_homepage_layout = normalize_utk_rwd_url(config_homepage) if config_homepage else ""
            config_homepage_normalized = config_homepage_layout.lower().rstrip('/')
            is_config_homepage_also_home = any(
                config_homepage_normalized == each.rstrip('/')
                for each in home_url_list
            ) or config_homepage_normalized in [
                'https://kham.com.tw',
                'https://ticket.com.tw',
                'https://tickets.udnfunlife.com'
            ]

            # Redirect only if homepage is different AND not a home page URL
            if config_homepage and not is_config_homepage_also_home and config_homepage_layout.lower() != url.lower():
                debug.log(f"[KHAM LOGIN] Redirecting to target: {config_homepage}")
                try:
                    await tab.get(config_homepage)
                    return tab
                except Exception as e:
                    debug.log(f"[KHAM LOGIN] Redirect failed: {e}")
            break

    # Check realname dialog
    await nodriver_kham_check_realname_dialog(tab, config_dict)

    # UDN's seat page asks for itself, after its login popup.
    is_udn_seat_page = util.is_site_url(url, 'udnfunlife.com') and 'utk0205' in url.lower()
    if not is_udn_seat_page and await _kham_is_left_to_user(tab, config_dict):
        return tab

    # KHAM UTK0205 seat selection page (graphical seat map with ticket type buttons)
    if (util.is_site_url(url, 'kham.com.tw') or is_rwd) and 'utk0205' in url.lower():
        debug.log("Detected KHAM UTK0205 seat selection page")

        is_seat_selection_success = await nodriver_kham_seat_main(tab, config_dict, ocr, domain_name)

        debug.log(f"KHAM seat selection result: {is_seat_selection_success}")

        # Return to avoid double processing by UTK0202/UTK0205 logic below
        return tab

    # UDN UTK0205 seat selection page (Feature 010: UDN seat auto select)
    # The seat map is the same as KHAM's, but the ticket type is picked per seat after
    # choosing it, and there is no order captcha.
    if is_udn_seat_page:
        is_seat_selection_success = await nodriver_udn_seat_page_main(tab, config_dict, ocr)

        if debug.enabled:
            debug.log(f"[UDN SEAT] Seat selection result: {is_seat_selection_success}")
            if is_seat_selection_success:
                debug.log("[SUCCESS] UDN seat selection completed")

        # Return to avoid double processing
        return tab

    # Activity Group page (UTK0201_040.aspx?AGID=)
    # This is a special page format for activity groups with realname requirements
    if 'utk0201_040.aspx?agid=' in url.lower():
        debug.log("Detected KHAM Activity Group page (UTK0201_040)")

        # Check realname dialog
        await nodriver_kham_check_realname_dialog(tab, config_dict)

        # Click buy button
        await nodriver_kham_go_buy_redirect(tab, domain_name)

    # Activity Group Item page (UTK0201_041.aspx?AGID=)
    # This page is a standard table.eventTABLE listing multiple performances /
    # ticket types on the SAME date (e.g. physical ticket vs welfare voucher),
    # each row carrying its own "立即訂購" button.
    # Issue #357: the buttons redirect to DIFFERENT pages
    # (physical -> UTK0201_000, voucher -> UTK0202), so the old
    # 'button.red[onclick*="UTK0202"]' selector only ever matched the voucher row
    # and clicked buttons[0], ignoring both selection mode and keyword_exclude.
    # Reuse date_auto_select, which filters eventTABLE rows (keyword_exclude),
    # applies the selection mode, and clicks the button inside the chosen row.
    if 'utk0201_041.aspx?agid=' in url.lower():
        debug.log("Detected KHAM Activity Group Item page (UTK0201_041)")

        # Check realname dialog first
        await nodriver_kham_check_realname_dialog(tab, config_dict)

        # Stage 4: select the correct performance row (keyword_exclude + mode aware)
        await nodriver_kham_date_auto_select(tab, domain_name, config_dict)

    # RWD product page: the performance list itself, filled in by XHR after load.
    # It has no buy button or captcha of its own, so the kham branch below is skipped.
    if is_rwd and 'utk0201_.aspx?product_id=' in url.lower():
        list_ready = await _utk_rwd_wait_for(
            tab, "(() => !!document.querySelector('#PerformanceListTable table.ss'))()", 3.0)
        if list_ready and config_dict["date_auto_select"]["enable"]:
            await nodriver_kham_product(tab, domain_name, config_dict)

    # Product page (UTK0201_.aspx?product_id=)
    if 'utk0201_.aspx?product_id=' in url.lower() and not is_rwd:
        is_event_page = len(url.split('/')) == 6

        if is_event_page:
            # Check realname dialog
            await nodriver_kham_check_realname_dialog(tab, config_dict)

            # Click buy button
            await nodriver_kham_go_buy_redirect(tab, domain_name)
            await tab.sleep(1.0)

            # Check if page changed after clicking buy button
            current_url = tab.target.url
            if 'utk0201_.aspx?product_id=' in current_url.lower():
                # Still on product page - check realname dialog and handle captcha
                await nodriver_kham_check_realname_dialog(tab, config_dict)

                # Handle captcha if enabled
                is_captcha_sent = False
                if config_dict["ocr_captcha"]["enable"]:
                    debug.log("Starting captcha processing for purchase page...")

                    model_name = url.split('/')[5] if len(url.split('/')) > 5 else "UTK0201"
                    if len(model_name) > 7:
                        model_name = model_name[:7]

                    is_captcha_sent = await nodriver_kham_captcha(tab, config_dict, ocr, model_name)

                if is_captcha_sent or _kham_is_captcha_by_hand(config_dict):
                    # Set ticket number
                    ticket_number = str(config_dict["ticket_number"])
                    try:
                        await tab.evaluate(f'''
                            (function() {{
                                const amountInput = document.querySelector('#AMOUNT');
                                if (amountInput && (amountInput.value === '' || amountInput.value === '0')) {{
                                    amountInput.value = '{ticket_number}';
                                    amountInput.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                }}
                            }})();
                        ''')
                    except:
                        pass

                    # Click add to cart
                    try:
                        btn_selector = 'button[onclick="addShoppingCart();return false;"]'
                        el_btn = await tab.query_selector(btn_selector)
                        if not el_btn:
                            # Try alternative selector
                            el_btn = await tab.query_selector('#addcart button.red')
                        if (el_btn and (is_captcha_sent or await _kham_is_count_set(tab))
                                and not await _kham_leave_submit_to_user(tab, config_dict)):
                            await el_btn.click()
                    except:
                        pass

    # Date selection page (UTK0201_00.aspx?product_id=)
    if 'utk0201_00.aspx?product_id=' in url.lower():
        is_event_page = len(url.split('/')) == 6

        # #456: a presale box stays on this URL; clicking 立即訂購 again would
        # clear what was typed into it.
        if is_event_page and await nodriver_kham_vip_auto_fill(tab, config_dict):
            return tab

        if is_event_page and config_dict["date_auto_select"]["enable"]:
            await nodriver_kham_product(tab, domain_name, config_dict)
    else:
        # A presale code is sent once per visit to the performance list.
        _state.pop("vip_sent", None)
        _state.pop("vip_send_failures", None)
        _state.pop("vip_waiting_label", None)

    # UDN specific handling
    if 'udnfunlife' in domain_name:
        # UDN logs in through a popup on the homepage, not on a UTK1306 page
        if 'utk01/utk0101_.aspx' in url.lower():
            await nodriver_udn_login(tab, config_dict, ocr)

        # UDN ticket selection (UTK0203 date/session selection)
        if 'utk0203_.aspx?product_id=' in url.lower():
            # Try layout format 1
            try:
                ticket_input = await tab.query_selector('input.yd_counterNum')
                if ticket_input:
                    await tab.evaluate(f'''
                        (function() {{
                            const input = document.querySelector('input.yd_counterNum');
                            if (input && input.value === '0') {{
                                input.value = '{config_dict["ticket_number"]}';
                            }}
                        }})();
                    ''')
                    btn_next = await tab.query_selector('#buttonNext')
                    if btn_next and not await _kham_leave_submit_to_user(tab, config_dict):
                        await btn_next.click()
                        # The stock check answers with a notice or a new page
                        if await _udn_wait_for_message(tab, CONST_UDN_LOGIN_WAIT):
                            await _udn_reload_after_refusal(tab, config_dict)
                            return tab
                else:
                    # Layout format 2 - use date selection
                    if config_dict["date_auto_select"]["enable"]:
                        await nodriver_kham_product(tab, domain_name, config_dict)
            except:
                pass

        # UDN UTK0204 area selection page (Feature 010: UDN area auto select)
        # URL pattern: .aspx?PERFORMANCE_ID=xxx&PRODUCT_ID=xxx (without PERFORMANCE_PRICE_AREA_ID)
        # This page shows available ticket areas for selection
        # Note: UTK0204 combines area selection and seat map on the same page
        if '.aspx?performance_id=' in url.lower() and 'product_id=' in url.lower():
            # Exclude seat selection page (UTK0205) which has PERFORMANCE_PRICE_AREA_ID
            if 'performance_price_area_id=' not in url.lower():
                debug.log("[UDN AREA] Detected UDN UTK0204 area selection page")

                if config_dict["area_auto_select"]["enable"]:
                    # UDN uses nodriver_kham_performance for area selection
                    # UDN selector: table.status > tbody > tr.status_tr (verified via MCP)
                    model_name = "UTK0204"

                    is_price_assign_by_bot, is_captcha_sent = await nodriver_kham_performance(
                        tab, config_dict, ocr, domain_name, model_name
                    )

                    debug.log(f"[UDN AREA] Area selection result: is_price_assign_by_bot={is_price_assign_by_bot}")

                    # Feature 010: UDN seat auto select
                    # After area selection, seat map may appear on the same page
                    # Check for seat map and perform seat selection if available
                    if is_price_assign_by_bot:
                        await tab.sleep(0.5)  # Wait for seat map to load
                        is_seat_success = await nodriver_udn_seat_main(tab, config_dict)
                        if debug.enabled:
                            debug.log(f"[UDN SEAT] Seat selection result: {is_seat_success}")
                            if is_seat_success:
                                debug.log("[SUCCESS] UDN seat selection and add to cart completed")

        # UDN UTK0222_02 fast purchase page (Feature 010: UDN quick buy)
        # URL pattern: UTK0222_02.aspx?PRODUCT_ID=xxx
        # This page shows: 1) Date selection 2) Performance selection 3) Area selection
        if 'utk0222_02.aspx' in url.lower():
            # Skip if this page's quick buy was already submitted (waiting for navigation)
            if _state.get("udn_quick_buy_submitted"):
                loaded_page = await _udn_page_load(tab)
                if loaded_page in ("", _state["udn_quick_buy_submitted"]):
                    # Refused (e.g. not enough tickets): start over on a fresh page
                    if await _udn_reload_after_refusal(tab, config_dict):
                        _state["udn_quick_buy_submitted"] = ""
                    return tab
                _state["udn_quick_buy_submitted"] = ""

            debug.log("[UDN QUICK BUY] Detected UTK0222_02 fast purchase page")

            try:
                # Step 1: Date selection (li.yd_datedBtn)
                if config_dict["date_auto_select"]["enable"]:
                    date_keyword = config_dict["date_auto_select"]["date_keyword"].strip()

                    date_result_raw = await tab.evaluate('''
                        (() => {
                            const dateBtns = document.querySelectorAll('li.yd_datedBtn');
                            const dates = [];
                            dateBtns.forEach((btn, idx) => {
                                dates.push({
                                    index: idx,
                                    text: btn.textContent.trim()
                                });
                            });
                            return { dates: dates, count: dates.length };
                        })()
                    ''')
                    date_result = util.parse_nodriver_result(date_result_raw)

                    if isinstance(date_result, dict) and date_result.get('count', 0) > 0:
                        dates = date_result.get('dates', [])
                        target_date_idx = None  # None means no match yet
                        keyword_matched = False

                        # Match date keyword (use JSON parsing like other platforms)
                        if date_keyword:
                            keywords = util.parse_keyword_string_to_array(date_keyword)

                            debug.log(f"[UDN QUICK BUY] Date keywords parsed: {keywords}")

                            for i, date_item in enumerate(dates):
                                date_text = date_item.get('text', '')
                                for kw in keywords:
                                    # Support AND logic (space-separated keywords)
                                    kw_parts = kw.split(' ') if ' ' in kw else [kw]
                                    all_match = all(part in date_text for part in kw_parts)
                                    if all_match:
                                        target_date_idx = i
                                        keyword_matched = True
                                        debug.log(f"[UDN QUICK BUY] Date matched: {date_text} with keyword: {kw}")
                                        break
                                if keyword_matched:
                                    break  # Early return when matched

                        # Fallback logic based on date_auto_fallback and mode
                        if not keyword_matched:
                            date_auto_fallback = config_dict.get("date_auto_fallback", False)
                            date_mode = config_dict["date_auto_select"].get("mode", "from top to bottom")

                            if date_auto_fallback:
                                debug.log(f"[UDN QUICK BUY] Date keyword not matched, fallback with mode: {date_mode}")

                                target_date_idx = util.get_target_index_by_mode(len(dates), date_mode)

                                if debug.enabled:
                                    selected_date = dates[target_date_idx].get('text', '') if target_date_idx is not None and target_date_idx < len(dates) else ''
                                    debug.log(f"[UDN QUICK BUY] Fallback selected date: {selected_date} (index: {target_date_idx})")
                            else:
                                # Strict mode: no fallback, use first date as default
                                target_date_idx = 0
                                debug.log(f"[UDN QUICK BUY] Fallback disabled, using first date")

                        # Click the date button
                        await tab.evaluate(f'''
                            (() => {{
                                const dateBtns = document.querySelectorAll('li.yd_datedBtn');
                                if (dateBtns[{target_date_idx}]) {{
                                    dateBtns[{target_date_idx}].click();
                                }}
                            }})()
                        ''')
                        await tab.sleep(0.3)

                # Step 2: Performance/Session selection (div.sd-btn.bg--gray)
                if config_dict["date_auto_select"]["enable"]:
                    perf_result_raw = await tab.evaluate('''
                        (() => {
                            const perfBtns = document.querySelectorAll('div.sd-btn.bg--gray');
                            const perfs = [];
                            perfBtns.forEach((btn, idx) => {
                                perfs.push({
                                    index: idx,
                                    text: btn.textContent.trim().replace(/\\s+/g, ' '),
                                    isActive: btn.classList.contains('active')
                                });
                            });
                            return { perfs: perfs, count: perfs.length };
                        })()
                    ''')
                    perf_result = util.parse_nodriver_result(perf_result_raw)

                    if isinstance(perf_result, dict) and perf_result.get('count', 0) > 0:
                        perfs = perf_result.get('perfs', [])
                        target_perf_idx = None  # None means no match yet
                        keyword_matched = False

                        # Check if any is already active
                        has_active = any(p.get('isActive') for p in perfs)

                        # Match performance keyword (use date_keyword for time/venue matching)
                        if date_keyword and not has_active:
                            keywords = util.parse_keyword_string_to_array(date_keyword)

                            for i, perf_item in enumerate(perfs):
                                perf_text = perf_item.get('text', '')
                                for kw in keywords:
                                    # Support AND logic (space-separated keywords)
                                    kw_parts = kw.split(' ') if ' ' in kw else [kw]
                                    all_match = all(part in perf_text for part in kw_parts)
                                    if all_match:
                                        target_perf_idx = i
                                        keyword_matched = True
                                        debug.log(f"[UDN QUICK BUY] Performance matched: {perf_text} with keyword: {kw}")
                                        break
                                if keyword_matched:
                                    break  # Early return when matched

                        # Fallback logic based on date_auto_fallback and mode
                        if not keyword_matched and not has_active:
                            date_auto_fallback = config_dict.get("date_auto_fallback", False)
                            date_mode = config_dict["date_auto_select"].get("mode", "from top to bottom")

                            if date_auto_fallback:
                                debug.log(f"[UDN QUICK BUY] Performance keyword not matched, fallback with mode: {date_mode}")

                                target_perf_idx = util.get_target_index_by_mode(len(perfs), date_mode)

                                if debug.enabled:
                                    selected_perf = perfs[target_perf_idx].get('text', '') if target_perf_idx is not None and target_perf_idx < len(perfs) else ''
                                    debug.log(f"[UDN QUICK BUY] Fallback selected performance: {selected_perf}")
                            else:
                                # Strict mode: default to first
                                target_perf_idx = 0

                        # Click the performance button if not already active
                        if not has_active and target_perf_idx is not None:
                            await tab.evaluate(f'''
                                (() => {{
                                    const perfBtns = document.querySelectorAll('div.sd-btn.bg--gray');
                                    if (perfBtns[{target_perf_idx}]) {{
                                        perfBtns[{target_perf_idx}].click();
                                    }}
                                }})()
                            ''')
                            await tab.sleep(0.3)

                # Step 3: Area selection
                # Get area keywords from config
                area_keyword = config_dict["area_auto_select"]["area_keyword"].strip() if config_dict["area_auto_select"]["enable"] else ""

                # Find all ticket rows from VISIBLE tables only
                # Each performance has its own table, controlled by parent .sd-target display
                ticket_info_raw = await tab.evaluate('''
                    (() => {
                        const tables = document.querySelectorAll('table.yd_ticketsTable');
                        const tickets = [];
                        tables.forEach((table) => {
                            // Check if this table's parent container is visible
                            let parent = table.parentElement;
                            let isVisible = true;
                            for (let i = 0; i < 5 && parent; i++) {
                                if (window.getComputedStyle(parent).display === 'none') {
                                    isVisible = false;
                                    break;
                                }
                                parent = parent.parentElement;
                            }
                            if (!isVisible) return;

                            // Get ticket rows from visible table
                            const rows = table.querySelectorAll('tr.main');
                            rows.forEach((row, idx) => {
                                const cells = row.querySelectorAll('td');
                                if (cells.length >= 5) {
                                    const areaName = cells[1] ? cells[1].textContent.trim() : '';
                                    const ticketType = cells[2] ? cells[2].textContent.trim() : '';
                                    const price = cells[3] ? cells[3].textContent.trim() : '';
                                    const buyBtn = cells[4] ? cells[4].querySelector('.yd_btn--link') : null;
                                    const fastcode = buyBtn ? buyBtn.getAttribute('fastcode') : null;
                                    const isDisabled = buyBtn ? buyBtn.style.cursor === 'default' : true;
                                    tickets.push({
                                        index: idx,
                                        areaName: areaName,
                                        ticketType: ticketType,
                                        price: price,
                                        fastcode: fastcode,
                                        isDisabled: isDisabled
                                    });
                                }
                            });
                        });
                        return { tickets: tickets };
                    })()
                ''')
                ticket_info = util.parse_nodriver_result(ticket_info_raw)

                if isinstance(ticket_info, dict) and 'tickets' in ticket_info:
                    tickets = ticket_info['tickets']
                    debug.log(f"[UDN QUICK BUY] Found {len(tickets)} ticket areas")

                    # Find matching area based on keyword (use JSON parsing like other platforms)
                    target_ticket = None
                    if area_keyword:
                        keywords = util.parse_keyword_string_to_array(area_keyword)

                        debug.log(f"[UDN QUICK BUY] Area keywords parsed: {keywords}")

                        # Get keyword_exclude for filtering
                        keyword_exclude = config_dict.get("keyword_exclude", "")

                        for kw in keywords:
                            if target_ticket:
                                break  # Early return when matched

                            # Support AND logic (space-separated keywords)
                            kw_parts = kw.split(' ') if ' ' in kw else [kw]

                            for ticket in tickets:
                                if ticket.get('isDisabled'):
                                    continue
                                area_name = ticket.get('areaName', '')

                                # Apply keyword_exclude filter
                                if keyword_exclude and util.reset_row_text_if_match_keyword_exclude(config_dict, area_name):
                                    debug.log(f"[UDN QUICK BUY] Excluded by keyword_exclude: {area_name}")
                                    continue

                                # Check AND logic - all parts must match
                                all_match = all(part in area_name for part in kw_parts)
                                if all_match:
                                    target_ticket = ticket
                                    debug.log(f"[UDN QUICK BUY] Matched area: {area_name} with keyword: {kw}")
                                    break

                    # If no keyword match, apply fallback logic based on area_auto_fallback and mode
                    if not target_ticket:
                        area_auto_fallback = config_dict.get("area_auto_fallback", False)
                        area_mode = config_dict["area_auto_select"].get("mode", "from top to bottom")

                        if area_auto_fallback:
                            # Filter available tickets (not disabled, has fastcode, respecting keyword_exclude)
                            available_tickets = []
                            keyword_exclude = config_dict.get("keyword_exclude", "")
                            for ticket in tickets:
                                if ticket.get('isDisabled') or not ticket.get('fastcode'):
                                    continue
                                area_name = ticket.get('areaName', '')
                                if keyword_exclude and util.reset_row_text_if_match_keyword_exclude(config_dict, area_name):
                                    continue
                                available_tickets.append(ticket)

                            if available_tickets:
                                debug.log(f"[UDN QUICK BUY] No keyword match, fallback with mode: {area_mode}")

                                target_ticket = util.get_target_item_from_matched_list(available_tickets, area_mode)

                                if target_ticket:
                                    debug.log(f"[UDN QUICK BUY] Fallback selected area: {target_ticket.get('areaName')}")
                        else:
                            # Strict mode: no fallback, don't select anything
                            debug.log(f"[UDN QUICK BUY] No keyword match, fallback disabled, waiting for manual selection")

                    # Click the buy button
                    if target_ticket and target_ticket.get('fastcode'):
                        fastcode = target_ticket['fastcode']
                        debug.log(f"[UDN QUICK BUY] Clicking buy button for area: {target_ticket.get('areaName')}, fastcode: {fastcode}")

                        await tab.evaluate(f'''
                            (() => {{
                                const btn = document.querySelector('.yd_btn--link[fastcode=' + JSON.stringify({json.dumps(fastcode)}) + ']');
                                if (btn && btn.style.cursor !== 'default') {{
                                    btn.click();
                                }}
                            }})()
                        ''')

                        # Step 4: Handle quantity selection dialog
                        # After clicking "立即購票", a lightbox appears with quantity input
                        # Wait for lightbox with retry
                        ticket_number = config_dict.get("ticket_number", 2)
                        lightbox_found = False

                        for retry in range(5):  # Retry up to 5 times (total 2.5s max)
                            await tab.sleep(0.5)

                            qty_set_raw = await tab.evaluate(f'''
                                (() => {{
                                    const activeLightbox = document.querySelector('.yd_lightbox.active');
                                    if (!activeLightbox) return {{ success: false, reason: 'no_lightbox' }};

                                    const qtyInput = activeLightbox.querySelector('#QRY2, .yd_counterNum');
                                    if (!qtyInput) return {{ success: false, reason: 'no_qty_input' }};

                                    // Get max limit
                                    const maxLimit = parseInt(qtyInput.getAttribute('perflimit') || '4');
                                    const targetQty = Math.min({ticket_number}, maxLimit);

                                    // Set quantity
                                    qtyInput.value = targetQty;
                                    qtyInput.dispatchEvent(new Event('input', {{ bubbles: true }}));
                                    qtyInput.dispatchEvent(new Event('change', {{ bubbles: true }}));

                                    return {{ success: true, qty: targetQty, max: maxLimit }};
                                }})()
                            ''')
                            qty_set = util.parse_nodriver_result(qty_set_raw)

                            if isinstance(qty_set, dict) and qty_set.get('success'):
                                lightbox_found = True
                                debug.log(f"[UDN QUICK BUY] Set quantity to {qty_set.get('qty')} (max: {qty_set.get('max')})")

                                await tab.sleep(0.3)

                                if await _kham_leave_submit_to_user(tab, config_dict):
                                    return tab

                                # Read before the click, which may leave the page. Without
                                # it a second order could not be told apart, so try again.
                                submitted_page = await _udn_page_load(tab)
                                if not submitted_page:
                                    return tab

                                # Click the "快速訂購" button
                                await tab.evaluate('''
                                    (() => {
                                        const activeLightbox = document.querySelector('.yd_lightbox.active');
                                        if (!activeLightbox) return;
                                        const submitBtn = activeLightbox.querySelector('#f_btn, input[value="快速訂購"], button.yd_btn--primary');
                                        if (submitBtn) {
                                            submitBtn.click();
                                        }
                                    })()
                                ''')

                                # Mark as submitted to prevent duplicate processing
                                _state["udn_quick_buy_submitted"] = submitted_page

                                debug.log("[UDN QUICK BUY] Clicked submit button, waiting for navigation...")

                                # Wait for navigation to checkout page
                                for nav_wait in range(10):  # Wait up to 5 seconds for navigation
                                    await tab.sleep(0.5)
                                    current_url = str(tab.target.url).lower()
                                    if 'utk0206' in current_url:
                                        debug.log("[UDN QUICK BUY] Successfully navigated to checkout page")
                                        break
                                break  # Exit retry loop after successful submit
                            else:
                                if retry == 4:  # Only print on last retry
                                    debug.log(f"[UDN QUICK BUY] Failed to set quantity after retries: {qty_set}")
                    else:
                        debug.log("[UDN QUICK BUY] No available ticket area found")

            except Exception as exc:
                debug.log(f"[UDN QUICK BUY] Error: {exc}")

    else:
        # Kham / Ticket.com.tw handling
        # Performance / area page (.aspx?performance_id= & product_id=)
        # Issue #357: activity-group physical tickets land on UTK0201_000.aspx,
        # which carries the SAME query string (performance_id + product_id +
        # activity_group_id) as the UTK0202 voucher page below. Distinguish by
        # FILE NAME, not activity_group_id: anything that is not UTK0202 is an
        # area page (salesTable) and must run the area + sold-out handler.
        if '.aspx?performance_id=' in url.lower() and 'product_id=' in url.lower() and 'utk0202' not in url.lower():
            model_name = url.split('/')[5] if len(url.split('/')) > 5 else "UTK0204"
            if len(model_name) > 7:
                model_name = model_name[:7]

            # Check realname dialog
            await nodriver_kham_check_realname_dialog(tab, config_dict)

            # Check captcha error
            if config_dict["ocr_captcha"]["enable"]:
                is_reset = await nodriver_kham_check_captcha_text_error(tab, config_dict)
                if is_reset:
                    await nodriver_kham_captcha(tab, config_dict, ocr, model_name)

            # Close dialog buttons (ticket.com.tw uses retry mechanism)
            if util.is_site_url(url, 'ticket.com.tw'):
                await nodriver_ticket_close_dialog_with_retry(tab, config_dict)
            else:
                try:
                    el_btn = await tab.query_selector('div.ui-dialog-buttonset > button.ui-button')
                    if el_btn:
                        await el_btn.click()
                except:
                    pass

            if config_dict["area_auto_select"]["enable"]:
                # Switch to auto seat
                is_seat_mode_ready = True
                if util.is_site_url(url, 'ticket.com.tw'):
                    # Ticket.com.tw uses different selector
                    await nodriver_ticket_switch_to_auto_seat(tab)
                else:
                    is_seat_mode_ready = await nodriver_kham_switch_to_auto_seat(tab, config_dict)
                if not is_seat_mode_ready:
                    # #458: an area click now would open the self-pick seat map.
                    return tab

                # Clean sold out rows (kham specific). Only strip the rows here;
                # do NOT location.reload() when all rows are sold out. A bare
                # location.reload() bypasses auto_reload_page_interval and reloads
                # the sold-out page in place every loop (~1x/sec), which Doc 13
                # (Simple Wait) and issue-322 both rule out. When every row is
                # sold out, nodriver_kham_performance() below sees zero area rows,
                # sets is_need_refresh, and reloads via the throttled Simple Wait
                # path instead.
                if util.is_site_url(url, 'kham.com.tw'):
                    try:
                        await tab.evaluate('''
                            (function() {
                                const soldoutRows = document.querySelectorAll('tr.Soldout');
                                soldoutRows.forEach(row => row.remove());
                            })();
                        ''')
                    except:
                        pass

                # An RWD area row only forwards its click to the seat-map <area>,
                # which arrives by XHR; a click before that goes nowhere.
                if is_rwd:
                    await _utk_rwd_wait_for(
                        tab, "(() => document.querySelectorAll('#mapdata area').length > 0)()", 2.0)

                # Area selection and captcha
                area_page_url = tab.target.url
                is_price_assign_by_bot, is_captcha_sent = await nodriver_kham_performance(
                    tab, config_dict, ocr, domain_name, model_name
                )

                # Set ticket number
                if util.is_site_url(url, 'ticket.com.tw'):
                    select_query = 'div.qty-select input[type="text"]'
                else:
                    select_query = '#AMOUNT'

                try:
                    await tab.evaluate(f'''
                        (function() {{
                            const input = document.querySelector('{select_query}');
                            if (input && (input.value === '' || input.value === '0')) {{
                                input.value = '{config_dict["ticket_number"]}';
                                input.dispatchEvent(new Event('change', {{ bubbles: true }}));
                            }}
                        }})();
                    ''')
                except:
                    pass

                # Check adjacent seat checkbox
                if config_dict["advanced"]["disable_adjacent_seat"]:
                    if util.is_site_url(url, 'ticket.com.tw'):
                        await nodriver_ticket_allow_not_adjacent_seat(tab, config_dict)
                    if util.is_site_url(url, 'kham.com.tw'):
                        await nodriver_kham_allow_not_adjacent_seat(tab, config_dict)

                # An area click may have opened the next page, which is not filled
                # yet and belongs to its own handler.
                is_left_to_user = (_kham_is_captcha_by_hand(config_dict) and is_price_assign_by_bot
                                   and tab.target.url == area_page_url and await _kham_is_count_set(tab))

                # Submit if captcha sent
                if is_captcha_sent or is_left_to_user:
                    try:
                        if util.is_site_url(url, 'ticket.com.tw'):
                            # ticket.com.tw uses <input type="submit"> with id ending in AddShopingCart
                            debug.log("[SUBMIT] Searching for ticket.com.tw submit button...")
                            el_btn = await tab.query_selector('input[id$="AddShopingCart"]')
                            if not el_btn:
                                # Fallback to <a> tag (for other possible layouts)
                                el_btn = await tab.query_selector('a[onclick="return chkCart();"]')
                        elif util.is_site_url(url, 'orders.ibon.com.tw'):
                            # ibon uses <a> tag with id containing AddShopingCart
                            debug.log("[SUBMIT] Searching for ibon submit button...")
                            el_btn = await tab.query_selector('a[id*="AddShopingCart"]')
                            if not el_btn:
                                # Fallback to generic button
                                el_btn = await tab.query_selector('a.btn.btn-primary.btn-block')
                        else:
                            # Kham
                            debug.log("[SUBMIT] Searching for Kham submit button...")
                            el_btn = await tab.query_selector('button[onclick="addShoppingCart();return false;"]')

                        if el_btn and await _kham_leave_submit_to_user(tab, config_dict):
                            return tab

                        if el_btn:
                            debug.log("[SUBMIT] Submit button found, scrolling into view...")
                            # Scroll button into view first (important for CDP click)
                            try:
                                await el_btn.scroll_into_view()
                                await tab.sleep(0.3)
                            except:
                                pass

                            debug.log("[SUBMIT] Clicking using CDP native click...")
                            # Use NoDriver CDP native click
                            await el_btn.click()
                            debug.log("[SUBMIT] Add shopping cart button clicked successfully!")

                            await _wait_after_cart_submit(tab, config_dict)
                        else:
                            debug.log("[SUBMIT] Add shopping cart button not found")
                    except Exception as exc:
                        debug.log(f"[SUBMIT] Click chkCart/addShoppingCart button fail: {exc}")

        # Ticket.com.tw UTK0205 seat selection page (graphical seat map)
        if util.is_site_url(url, 'ticket.com.tw') and 'utk0205' in url.lower():
            debug.log("Detected ticket.com.tw UTK0205 seat selection page")

            is_seat_selection_success = await nodriver_ticket_seat_main(tab, config_dict, ocr, domain_name)

            debug.log(f"Seat selection result: {is_seat_selection_success}")

        # UTK0202 page - Activity Group voucher ticket selection (new format)
        # URL: UTK0202_.aspx?PERFORMANCE_ID=xxx&PRODUCT_ID=xxx&ACTIVITY_GROUP_ID=xxx&ACTIVITY_GROUP_ITEM_ID=xxx
        # Issue #357: must match the UTK0202 file name explicitly, otherwise the
        # physical-ticket UTK0201_000 area page (identical query string) is
        # wrongly treated as a captcha page and spins forever on empty OCR.
        if 'utk0202' in url.lower() and '.aspx?performance_id=' in url.lower() and 'activity_group_id=' in url.lower():
            model_name = url.split('/')[5] if len(url.split('/')) > 5 else "UTK0202"
            if len(model_name) > 7:
                model_name = model_name[:7]

            debug.log(f"Detected UTK0202 Activity Group ticket page, model: {model_name}")

            # Check realname dialog
            await nodriver_kham_check_realname_dialog(tab, config_dict)

            # Handle captcha if enabled
            is_captcha_sent = False
            if config_dict["ocr_captcha"]["enable"]:
                is_captcha_sent = await nodriver_kham_captcha(tab, config_dict, ocr, model_name)

            if is_captcha_sent or _kham_is_captcha_by_hand(config_dict):
                # Set ticket number by clicking + button
                ticket_number = int(config_dict["ticket_number"])
                set_result = None
                try:
                    # A refused captcha comes back to a page whose count is already
                    # set, so only the missing clicks are added.
                    set_result = await tab.evaluate(f'''
                        (function() {{
                            // Try multiple selectors for + button
                            let plusBtn = document.querySelector('button.plus');
                            if (!plusBtn) {{
                                plusBtn = document.querySelector('button[onclick*="opera1"][onclick*="true"]');
                            }}
                            if (!plusBtn) {{
                                // Try by text content
                                const buttons = document.querySelectorAll('button');
                                for (let btn of buttons) {{
                                    if (btn.textContent.trim() === '+') {{
                                        plusBtn = btn;
                                        break;
                                    }}
                                }}
                            }}

                            if (plusBtn) {{
                                const amountInput = document.querySelector('#AMOUNT');
                                const current = parseInt(amountInput ? amountInput.value : '') || 0;
                                for (let i = current; i < {ticket_number}; i++) {{
                                    plusBtn.click();
                                }}
                                return amountInput ? amountInput.value : '{ticket_number}';
                            }}

                            // Fallback: directly set input value
                            const amountInput = document.querySelector('#AMOUNT');
                            if (amountInput) {{
                                amountInput.value = '{ticket_number}';
                                amountInput.dispatchEvent(new Event('input', {{ bubbles: true }}));
                                amountInput.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                if (typeof checkNum === 'function') {{
                                    checkNum(amountInput);
                                }}
                                return amountInput.value + ' (fallback)';
                            }}
                            return null;
                        }})();
                    ''')
                    debug.log(f"Ticket number set to: {set_result}")
                except Exception as exc:
                    debug.log(f"Set ticket number error: {exc}")

                # Click add to cart
                try:
                    btn_selector = 'button[onclick="addShoppingCart();return false;"]'
                    el_btn = await tab.query_selector(btn_selector)
                    if not el_btn:
                        # Try alternative selector
                        el_btn = await tab.query_selector('#addcart button.red')
                    if not is_captcha_sent and str(set_result or "0").startswith("0"):
                        return tab  # OCR off and no count set: nothing to buy yet
                    if el_btn and await _kham_leave_submit_to_user(tab, config_dict):
                        return tab
                    if el_btn:
                        await el_btn.click()
                        debug.log("Clicked add to cart button")
                except:
                    pass

        # UTK0202/UTK0205 page - Ticket number selection page
        # URL: UTK0202_.aspx?PERFORMANCE_ID=xxx&PERFORMANCE_PRICE_AREA_ID=xxx
        # RWD UTK0202 also comes without PERFORMANCE_PRICE_AREA_ID: 中信's date
        # list opens it with every area of the performance on one page.
        is_rwd_amount_page = is_rwd and '/utk0202_.aspx?performance_id=' in url.lower()
        if ('.aspx?performance_id=' in url.lower() and 'performance_price_area_id=' in url.lower()) or is_rwd_amount_page:
            model_name = url.split('/')[5] if len(url.split('/')) > 5 else "UTK0202"
            if len(model_name) > 7:
                model_name = model_name[:7]

            debug.log(f"Detected UTK0202/UTK0205 ticket number selection page, model: {model_name}")

            # RWD: pick the row before any OCR. Nothing to buy (sold out, no
            # keyword match) reloads at the area-page pace instead of submitting.
            if is_rwd_amount_page and not await nodriver_utk_rwd_assign_ticket_number(tab, url, config_dict):
                if not is_page_reload_enabled(config_dict, debug, "CPBL AMOUNT"):
                    return tab
                try:
                    await tab.reload()
                except Exception as exc:
                    debug.log(f"[CPBL AMOUNT] Reload exception: {exc}")
                reload_interval = util.get_reload_interval(config_dict)
                await tab.sleep(max(reload_interval, CONST_KHAM_RELOAD_SETTLE))
                return tab

            is_captcha_sent = False

            # Check captcha error dialog FIRST (before checking filled state).
            # An error dialog means the server has refreshed the captcha image,
            # so the old value in the input field is stale and must be cleared.
            if config_dict["ocr_captcha"]["enable"]:
                is_reset = await nodriver_kham_check_captcha_text_error(tab, config_dict)
                if is_reset:
                    is_captcha_sent = await nodriver_kham_captcha(tab, config_dict, ocr, model_name)

            # Then check if captcha is already filled (from previous page or above OCR)
            if config_dict["ocr_captcha"]["enable"] and not is_captcha_sent:
                try:
                    captcha_value = await tab.evaluate('''
                        (function() {
                            const input = document.querySelector('input[value="驗證碼"]') ||
                                        document.querySelector('input[placeholder="驗證碼"]') ||
                                        document.querySelector('input[placeholder="請輸入圖片上符號"]') ||
                                        document.querySelector('input[type="text"][maxlength="4"]');
                            return input ? input.value : null;
                        })();
                    ''')
                    if captcha_value and len(captcha_value) == 4 and captcha_value != "驗證碼":
                        is_captcha_sent = True
                        debug.log(f"[CAPTCHA] Already filled: {captcha_value}")
                except:
                    pass

            # Check adjacent seat checkbox
            if config_dict["advanced"]["disable_adjacent_seat"]:
                if util.is_site_url(url, 'ticket.com.tw'):
                    await nodriver_ticket_allow_not_adjacent_seat(tab, config_dict)
                else:
                    await nodriver_kham_allow_not_adjacent_seat(tab, config_dict)

            # Close dialog buttons (ticket.com.tw uses retry mechanism)
            if util.is_site_url(url, 'ticket.com.tw'):
                await nodriver_ticket_close_dialog_with_retry(tab, config_dict)
            else:
                try:
                    el_btn = await tab.query_selector('div.ui-dialog-buttonset > button.ui-button')
                    if el_btn:
                        await el_btn.click()
                except:
                    pass

            # Handle captcha only if not already sent
            if config_dict["ocr_captcha"]["enable"] and not is_captcha_sent:
                is_captcha_sent = await nodriver_kham_captcha(tab, config_dict, ocr, model_name)

            # Set ticket number
            # For Kham UTK0202 page, there may be multiple ticket types (原價, 身心障礙票, etc.)
            # We need to select the correct input based on ticket type name
            if is_rwd_amount_page:
                pass  # assigned at the top of this branch
            elif util.is_site_url(url, 'ticket.com.tw'):
                select_query = 'div.qty-select input[type="text"]'
                try:
                    await tab.evaluate(f'''
                        (function() {{
                            const input = document.querySelector('{select_query}');
                            if (input && (input.value === '' || input.value === '0')) {{
                                input.value = '{config_dict["ticket_number"]}';
                                input.dispatchEvent(new Event('change', {{ bubbles: true }}));
                            }}
                        }})();
                    ''')
                    debug.log(f"Ticket number set to: {config_dict['ticket_number']}")
                except Exception as exc:
                    debug.log(f"Set ticket number error: {exc}")
            elif util.is_site_url(url, 'orders.ibon.com.tw'):
                # ibon - uses SELECT dropdown for ticket number
                select_query = 'select[id*="AMOUNT_DDL"]'
                try:
                    await tab.evaluate(f'''
                        (function() {{
                            const select = document.querySelector('{select_query}');
                            if (select) {{
                                const targetValue = '{config_dict["ticket_number"]}';
                                // Check if option exists
                                const option = Array.from(select.options).find(opt => opt.value === targetValue);
                                if (option) {{
                                    select.value = targetValue;
                                    select.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                    console.log('[IBON TICKET] Set to: ' + targetValue);
                                    return true;
                                }} else {{
                                    console.log('[IBON TICKET] Target value not available: ' + targetValue);
                                    return false;
                                }}
                            }}
                            console.log('[IBON TICKET] SELECT not found');
                            return false;
                        }})();
                    ''')
                    debug.log(f"[IBON TICKET] Ticket number set to: {config_dict['ticket_number']}")
                except Exception as exc:
                    debug.log(f"[IBON TICKET] Set ticket number error: {exc}")
            else:
                # Kham - find the correct ticket type input using pure JavaScript
                try:
                    # Build exclude keywords list for JavaScript
                    exclude_keywords = []
                    if "keyword_exclude" in config_dict:
                        keyword_exclude_str = config_dict["keyword_exclude"].strip()
                        try:
                            # Try JSON format first (standard storage format)
                            # Example: "\"輪椅\",\"身障\"" → ["輪椅", "身障"]
                            exclude_keywords = json.loads("[" + keyword_exclude_str + "]")
                        except:
                            # Fallback: semicolon-separated format (Issue #23)
                            if util.CONST_KEYWORD_DELIMITER in keyword_exclude_str:
                                exclude_keywords = [k.strip() for k in keyword_exclude_str.split(util.CONST_KEYWORD_DELIMITER) if k.strip()]
                            else:
                                # Single keyword
                                exclude_keywords = [keyword_exclude_str] if keyword_exclude_str else []

                    exclude_keywords_json = json.dumps(exclude_keywords)

                    # Execute all logic in JavaScript to avoid DOM element passing issues
                    result = await tab.evaluate(f'''
                        (function() {{
                            const ticketNumber = '{config_dict["ticket_number"]}';
                            const excludeKeywords = {exclude_keywords_json};

                            // Get all ticket type inputs
                            const inputs = document.querySelectorAll('input.numbox[type="number"][id="AMOUNT"]');
                            console.log('[TICKET] Found ' + inputs.length + ' ticket type inputs');

                            if (inputs.length === 0) {{
                                return {{ success: false, message: 'No ticket inputs found' }};
                            }}

                            // Find the first non-excluded ticket type
                            for (let i = 0; i < inputs.length; i++) {{
                                const input = inputs[i];
                                const key = input.getAttribute('key');

                                    if (!key) continue;

                                    // Get ticket type name
                                const nameInput = document.getElementById(key + '_NAME');
                                const typeName = nameInput ? nameInput.value : '';

                                    console.log('[TICKET] Type: ' + typeName + ' (key: ' + key + ')');

                                    // Check exclude keywords
                                let excluded = false;
                                if (typeName && excludeKeywords.length > 0) {{
                                        const lowerTypeName = typeName.toLowerCase();
                                    for (let j = 0; j < excludeKeywords.length; j++) {{
                                        const keyword = excludeKeywords[j].toLowerCase();
                                        if (keyword && lowerTypeName.includes(keyword)) {{
                                                console.log('[TICKET] Excluded: ' + typeName);
                                                excluded = true;
                                                break;
                                            }}
                                        }}
                                    }}

                                if (excluded) continue;

                                // Found valid ticket type - click + button via opera1
                                console.log('[TICKET] Selected: ' + typeName);
                                const currentValue = parseInt(input.value) || 0;
                                const targetValue = parseInt(ticketNumber);

                                if (currentValue < targetValue) {{
                                    // Try to find and call opera1 function
                                    if (typeof opera1 === 'function') {{
                                        for (let clicks = currentValue; clicks < targetValue; clicks++) {{
                                            opera1(key, true);  // true = increase
                                            console.log('[TICKET] Called opera1(' + key + ', true) - click ' + (clicks + 1));
                                        }}
                                    }} else {{
                                        // Fallback: directly set value
                                        input.value = ticketNumber;
                                        input.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                        console.log('[TICKET] Set to: ' + ticketNumber + ' (fallback)');
                                    }}
                                }}

                                return {{
                                    success: true,
                                    typeName: typeName,
                                    key: key,
                                    value: ticketNumber
                                }};
                                }}

                            return {{ success: false, message: 'All ticket types excluded' }};
                            }})();
                    ''')

                    if debug.enabled:
                        # NoDriver returns a complex format, just confirm execution
                        debug.log(f"[TICKET] Ticket selection JavaScript executed")

                except Exception as exc:
                    debug.log(f"Set ticket number error: {exc}")

            # Submit if captcha sent and ticket number assigned
            if is_captcha_sent or (_kham_is_captcha_by_hand(config_dict) and await _kham_is_count_set(tab)):
                # Check if login is required (Kham only)
                need_login = False
                if util.is_site_url(url, 'kham.com.tw'):
                    try:
                            login_id = await tab.query_selector('#LOGIN_ID')
                            login_pwd = await tab.query_selector('#LOGIN_PWD')

                            if login_id and login_pwd:
                                # Check if login fields are visible
                                is_visible = await tab.evaluate('''
                                    (function() {
                                        const block1 = document.getElementById('LOGIN_BLOCK1');
                                        const block2 = document.getElementById('LOGIN_BLOCK2');
                                        if (block1 && block2) {
                                            const style1 = window.getComputedStyle(block1);
                                            const style2 = window.getComputedStyle(block2);
                                            return style1.display !== 'none' && style2.display !== 'none';
                                        }
                                        return false;
                                    })();
                                ''')

                                if is_visible:
                                    need_login = True
                                    debug.log("[LOGIN REQUIRED] Login fields detected - triggering idle mechanism")
                    except Exception as e:
                        debug.log(f"Login detection error: {e}")

                # If login required, skip submit and let the next loop retry.
                # Idle triggering belongs to the settings/Web UI layer; with
                # auto-login configured, nodriver_kham_login handles this case.
                # With auto-submit off there is no submit to skip: the user logs in
                # on the filled page and submits it.
                if need_login and config_dict["ocr_captcha"]["force_submit"]:
                    debug.log("[LOGIN REQUIRED] Skip submit - waiting for login (auto-login or manual)")
                else:
                    # Normal submit flow
                    try:
                        if util.is_site_url(url, 'ticket.com.tw'):
                            # ticket.com.tw uses <input type="submit"> with id ending in AddShopingCart
                            debug.log("[SUBMIT] Searching for ticket.com.tw submit button...")
                            el_btn = await tab.query_selector('input[id$="AddShopingCart"]')
                            if not el_btn:
                                # Fallback to <a> tag
                                el_btn = await tab.query_selector('a[onclick="return chkCart();"]')
                        elif util.is_site_url(url, 'orders.ibon.com.tw'):
                            # ibon uses <a> tag with id containing AddShopingCart
                            debug.log("[SUBMIT] Searching for ibon submit button...")
                            el_btn = await tab.query_selector('a[id*="AddShopingCart"]')
                            if not el_btn:
                                # Fallback to generic button
                                el_btn = await tab.query_selector('a.btn.btn-primary.btn-block')
                        else:
                            # Kham
                            debug.log("[SUBMIT] Searching for Kham submit button...")
                            el_btn = await tab.query_selector('button[onclick="addShoppingCart();return false;"]')

                        if el_btn and await _kham_leave_submit_to_user(tab, config_dict):
                            return tab

                        if el_btn:
                            debug.log("[SUBMIT] Submit button found, scrolling into view...")
                            # Scroll button into view first (important for CDP click)
                            try:
                                await el_btn.scroll_into_view()
                                await tab.sleep(0.3)
                            except:
                                pass

                            debug.log("[SUBMIT] Clicking using CDP native click...")
                            # Use NoDriver CDP native click
                            await el_btn.click()
                            debug.log("[SUBMIT] Add shopping cart button clicked successfully!")

                            await _wait_after_cart_submit(tab, config_dict)
                        else:
                            debug.log("[SUBMIT] Add shopping cart button not found")
                    except Exception as exc:
                        if debug.enabled:
                            debug.log(f"[SUBMIT] Click chkCart/addShoppingCart button fail: {exc}")
                            import traceback
                            traceback.print_exc()

        # Login page handling (UTK1306)
        if '/utk13/utk1306_.aspx' in url.lower():
            # Close dialog buttons
            try:
                el_btn = await tab.query_selector('div.ui-dialog-buttonset > button.ui-button')
                if el_btn:
                    await el_btn.click()
            except:
                pass

            if config_dict["ocr_captcha"]["enable"]:
                model_name = url.split('/')[5] if len(url.split('/')) > 5 else "UTK1306"
                if len(model_name) > 7:
                    model_name = model_name[:7]

                # Handle captcha
                await nodriver_kham_captcha(tab, config_dict, ocr, model_name)

                # UDN login (Feature 010: uses same UTK backend as KHAM)
                if 'udnfunlife' in domain_name:
                    udn_account = config_dict["accounts"]["udn_account"]
                    udn_password = config_dict["accounts"]["udn_password"].strip()
                    if len(udn_account) > 4:
                        debug.log(f"[UDN LOGIN] Attempting login with account: {udn_account[:3]}***")
                        await nodriver_kham_login(tab, udn_account, udn_password, ocr, config_dict=config_dict)

                # Each account is filled only on its own site: the RWD team sites
                # are normalized onto this same login URL, and must never receive
                # KHAM or ticket.com.tw credentials.
                # Kham login
                kham_account = config_dict["accounts"]["kham_account"]
                kham_password = config_dict["accounts"]["kham_password"].strip()
                if len(kham_account) > 4 and domain_name.endswith('kham.com.tw'):
                    await nodriver_kham_login(tab, kham_account, kham_password, ocr, config_dict=config_dict)

                # Ticket.com.tw login
                ticket_account = config_dict["accounts"]["ticket_account"]
                ticket_password = config_dict["accounts"]["ticket_password"].strip()
                if len(ticket_account) > 4 and domain_name.endswith('ticket.com.tw'):
                    # Use dedicated ticket login function (different selectors)
                    await nodriver_ticket_login(tab, ticket_account, ticket_password, config_dict)

    # Check if reached checkout page (ticket purchase successful)
    if CONST_KHAM_CHECKOUT_PATH in url.lower():
        # Reset quick buy flag since we've reached checkout
        _state["udn_quick_buy_submitted"] = ""

        # Show success message (only once)
        if debug.enabled:
            if not _state["shown_checkout_message"]:
                debug.log("[SUCCESS] Reached checkout page - ticket purchase successful!")
        _state["shown_checkout_message"] = True

        # Play sound notification (only once)
        if not _state["played_sound_order"]:
            if config_dict["advanced"]["play_sound"]["order"]:
                play_sound_while_ordering(config_dict)
            send_discord_notification(config_dict, "order", "KHAM")
            send_telegram_notification(config_dict, "order", "KHAM")
        _state["played_sound_order"] = True

        # If headless mode, open browser to show checkout page (only once)
        if config_dict["advanced"]["headless"]:
            if not _state["is_popup_checkout"]:
                import webbrowser
                checkout_url = raw_url
                print(f"搶票成功，請前往該帳號訂單查看: {checkout_url}")
                webbrowser.open_new(checkout_url)
                _state["is_popup_checkout"] = True

    return tab

# ====================================================================================
# Ticket Platform (ticket.com.tw / 年代售票)
# ====================================================================================

async def nodriver_ticket_login(tab, account, password, config_dict):
    """
    年代售票登入

    [TESTED] 已完整測試 - T004 暫停機制補完
    [TESTED] 已完整測試 - 登入邏輯驗證

    URL: https://ticket.com.tw/application/utk13/utk1306_.aspx
    """
    # 函數開始檢查暫停 [T004修正]
    if await check_and_handle_pause(config_dict):
        return False

    ret = False
    debug = util.create_debug_logger(config_dict)

    # Find email/account input - Use ID selector
    el_email = None
    try:
        el_email = await tab.query_selector('#ctl00_ContentPlaceHolder1_M_ACCOUNT')
    except Exception as exc:
        debug.log("Find account input fail:", exc)

    # Input account
    is_email_sent = False
    if el_email:
        try:
            inputed_text = await tab.evaluate('document.querySelector("#ctl00_ContentPlaceHolder1_M_ACCOUNT").value')
            if not inputed_text or len(inputed_text) == 0:
                await el_email.send_keys(account)
                is_email_sent = True
            else:
                if inputed_text == account:
                    is_email_sent = True
        except Exception as exc:
            debug.log("Input account fail:", exc)

    # Find password input - Use ID selector
    el_pass = None
    if is_email_sent:
        try:
            el_pass = await tab.query_selector('#ctl00_ContentPlaceHolder1_M_PASSWORD')
        except Exception as exc:
            debug.log("Find password input fail:", exc)

    # Input password
    is_password_sent = False
    if el_pass:
        try:
            inputed_text = await tab.evaluate('document.querySelector("#ctl00_ContentPlaceHolder1_M_PASSWORD").value')
            if not inputed_text or len(inputed_text) == 0:
                await el_pass.click()
                if len(password) > 0:
                    await el_pass.send_keys(password)
                    is_password_sent = True
                await tab.sleep(0.1)
        except Exception as exc:
            debug.log("Input password fail:", exc)

    # Click login button - Use ID selector
    if is_password_sent:
        try:
            el_btn = await tab.query_selector('#ctl00_ContentPlaceHolder1_LOGIN_BTN')
            if el_btn:
                await el_btn.click()
                ret = True
                debug.log("[TICKET LOGIN] Login button clicked")
        except Exception as exc:
            debug.log("Click login button fail:", exc)

    return ret

def _match_seat_type_button(buttons, area_keyword):
    """The first button named by an area keyword, or None when none is.

    area_keyword is the raw setting: keywords are tried in order (comma = OR,
    space = AND). Buttons whose label could not be read never match.
    """
    for keyword in util.parse_keyword_string_to_array(area_keyword):
        words = [util.format_keyword_string(w) for w in str(keyword).split(' ') if w]
        for button in buttons:
            text = util.format_keyword_string(button.get('text', ''))
            if text and words and all(w in text for w in words):
                return button
    return None


async def nodriver_kham_seat_type_auto_select(tab, config_dict, area_keyword_item):
    """
    寬宏售票 - 自動選擇票別 (UTK0205 座位選擇頁面)
    選擇票價類型，如原價、身障、陪同者等
    HTML structure: <button class="green" onclick="setType(...)">原價-NT$3,680</button>
    使用 CDP DOMSnapshot 穿透 DOM，避免 JavaScript 載入時機問題
    參考年代售票 nodriver_ticket_seat_type_auto_select 成功實作
    """
    debug = util.create_debug_logger(config_dict)
    is_seat_type_assigned = False
    # Tells nodriver_kham_seat_main apart "no seat type is usable" (the page
    # has loaded and this area is spent) from "no buttons yet" (still loading):
    # both return False here.
    _state["kham_seat_types_exhausted"] = False

    try:
        from zendriver import cdp

        # Step 1: Capture DOM snapshot
        debug.log("[KHAM SEAT TYPE] Capturing DOM snapshot...")

        try:
            documents, strings = await tab.send(cdp.dom_snapshot.capture_snapshot(
                computed_styles=[],
                include_dom_rects=True
            ))
        except Exception as snapshot_exc:
            debug.log(f"[KHAM SEAT TYPE] ERROR capturing snapshot: {snapshot_exc}")
            # Fallback: try simple JavaScript method
            debug.log("[KHAM SEAT TYPE] Falling back to JavaScript method...")

            buttons_data = await tab.evaluate('''
                (function() {
                    const buttons = document.querySelectorAll('button[onclick*="setType"]');
                    const result = [];
                    buttons.forEach((btn) => {
                        result.push({
                            text: btn.textContent.trim(),
                            disabled: btn.disabled
                        });
                    });
                    return result;
                })();
            ''')

            # 轉換 CDP 格式為 Python list
            buttons_list = []
            if isinstance(buttons_data, list):
                for item in buttons_data:
                    if isinstance(item, list) and len(item) == 2:
                        val_obj = item[1]
                        if isinstance(val_obj, dict) and 'value' in val_obj:
                            obj_data = val_obj['value']
                            btn_info = {}
                            if isinstance(obj_data, list):
                                for prop in obj_data:
                                    if isinstance(prop, list) and len(prop) == 2:
                                        key = prop[0]
                                        val = prop[1].get('value') if isinstance(prop[1], dict) else prop[1]
                                        btn_info[key] = val
                            buttons_list.append(btn_info)

            debug.log(f"[KHAM SEAT TYPE] Found {len(buttons_list)} button(s) via JavaScript fallback")

            # 簡化邏輯：直接使用 JavaScript 找到的按鈕
            if len(buttons_list) > 0:
                # 直接點擊第一個可用按鈕
                result = await tab.evaluate('''
                    (function() {
                        const buttons = document.querySelectorAll('button[onclick*="setType"]');
                        for (let btn of buttons) {
                            if (!btn.disabled) {
                                btn.click();
                                return true;
                            }
                        }
                        return false;
                    })();
                ''')

                if isinstance(result, list) and len(result) == 2:
                    is_seat_type_assigned = result[1].get('value', False) if isinstance(result[1], dict) else result
                else:
                    is_seat_type_assigned = result

                debug.log(f"[KHAM SEAT TYPE] JavaScript fallback click result: {is_seat_type_assigned}")

                debug.log(f"[KHAM SEAT TYPE] Assignment result: {is_seat_type_assigned}")

                return is_seat_type_assigned

            raise snapshot_exc

        # Step 2: Search for ticket type buttons
        ticket_buttons = []

        debug.log(f"[KHAM SEAT TYPE] documents type: {type(documents)}, len: {len(documents) if documents else 0}")

        if documents and len(documents) > 0:
            document_snapshot = documents[0]
            nodes = document_snapshot.nodes

            # Extract node information
            node_names = [strings[i] for i in nodes.node_name]
            node_values = [strings[i] if i >= 0 else '' for i in nodes.node_value]
            attributes_list = nodes.attributes
            backend_node_ids = list(nodes.backend_node_id)

            debug.log(f"[KHAM SEAT TYPE] Total nodes in snapshot: {len(node_names)}")

            # Step 3: Search for buttons with setType onclick
            for i, node_name in enumerate(node_names):
                if node_name.upper() == 'BUTTON':
                    # Parse attributes
                    attrs = {}
                    if i < len(attributes_list):
                        attr_indices = attributes_list[i]
                        for j in range(0, len(attr_indices), 2):
                            if j + 1 < len(attr_indices):
                                key = strings[attr_indices[j]]
                                val = strings[attr_indices[j + 1]]
                                attrs[key] = val

                    # Check if this is a ticket type button (onclick contains setType)
                    onclick = attrs.get('onclick', '')
                    button_class = attrs.get('class', '')
                    button_disabled = 'disabled' in attrs

                    if 'setType' in onclick:
                        # Get button text from child text nodes
                        # Strategy 1: Search for first non-empty text node in children
                        button_text = ''
                        for j in range(i + 1, min(i + 10, len(node_names))):  # Check next 10 nodes
                            if node_names[j] == '#text':
                                text_content = node_values[j].strip()
                                if text_content and len(text_content) > 0:
                                    button_text = text_content
                                    debug.log(f"[KHAM SEAT TYPE] Extracted text from node {j}: '{button_text}'")
                                    break
                            # Stop when encountering another element (DIV, BUTTON, etc.)
                            elif node_names[j] in ['DIV', 'BUTTON', 'INPUT', 'SPAN', 'A']:
                                break

                        # Strategy 2: Fallback - Extract from onclick attribute if text is empty
                        if not button_text and 'setType' in onclick:
                            import re
                            match = re.search(r"setType\('[^']*','([^']*)'\)", onclick)
                            if match:
                                button_text = match.group(1)
                                debug.log(f"[KHAM SEAT TYPE] Extracted text from onclick: '{button_text}'")

                        ticket_buttons.append({
                            'backend_node_id': backend_node_ids[i],
                            'class': button_class,
                            'onclick': onclick,
                            'disabled': button_disabled,
                            'text': button_text,
                            'index': i
                        })

                        debug.log(f"[KHAM SEAT TYPE] Found button #{len(ticket_buttons)}: text='{button_text}', disabled={button_disabled}")

        debug.log(f"[KHAM SEAT TYPE] Found {len(ticket_buttons)} ticket type button(s)")

        if len(ticket_buttons) == 0:
            debug.log("[KHAM SEAT TYPE] No ticket type buttons found")
            return False

        # Step 4: Filter disabled buttons, then apply keyword_exclude here so that
        # keyword matching and the first-button fallback below share one clean
        # candidate list -- an excluded seat type can never be auto-picked.
        #
        # Guard the empty text: is_row_match_keyword reports a match for empty
        # text, so a button whose label could not be extracted would otherwise
        # count as excluded and drop out of the first-button fallback too.
        enabled_buttons = []
        for btn in ticket_buttons:
            if btn['disabled']:
                continue
            button_text = btn.get('text', '')
            if button_text and util.reset_row_text_if_match_keyword_exclude(config_dict, button_text):
                debug.log(f"[KHAM SEAT TYPE] Excluded by keyword_exclude: {button_text}")
                continue
            enabled_buttons.append(btn)

        debug.log(f"[KHAM SEAT TYPE] Found {len(enabled_buttons)} enabled button(s)")

        if len(enabled_buttons) == 0:
            debug.log("[KHAM SEAT TYPE] All buttons are disabled or excluded")
            _state["kham_seat_types_exhausted"] = True
            return False

        # Step 5: Match and select button using Python logic
        matched_button = _match_seat_type_button(enabled_buttons, area_keyword_item)
        if matched_button is not None:
            debug.log(f"[KHAM SEAT TYPE] Matched: {matched_button['text']}")

        # If no keyword match found, use first enabled button
        if matched_button is None and len(enabled_buttons) > 0:
            matched_button = enabled_buttons[0]
            debug.log(f"[KHAM SEAT TYPE] No keyword match, using first button: {matched_button.get('text', '')}")

        # Step 6: Click the matched button with JavaScript (btn.click()); the CDP steps below
        # only locate and scroll the element, no mouse event is dispatched
        if matched_button is not None:
            button_text = matched_button.get('text', '')
            backend_node_id = matched_button.get('backend_node_id')

            try:
                debug.log(f"[KHAM SEAT TYPE] Clicking button via CDP: {button_text}")

                is_seat_type_assigned = False

                # Step 6.1: Convert backend_node_id to node_id using CDP DOM
                if backend_node_id is not None:
                    try:
                        debug.log(f"[KHAM SEAT TYPE] Using backend_node_id={backend_node_id}")

                        # Get document first
                        await tab.send(cdp.dom.get_document())

                        # Convert backend_node_id to node_id
                        push_result = await tab.send(cdp.dom.push_nodes_by_backend_ids_to_frontend([backend_node_id]))
                        if push_result and len(push_result) > 0:
                            node_id = push_result[0]

                            debug.log(f"[KHAM SEAT TYPE] Converted to node_id={node_id}")

                            # Step 6.2: Scroll into view to ensure element is visible
                            try:
                                await tab.send(cdp.dom.scroll_into_view_if_needed(node_id=node_id))
                                debug.log(f"[KHAM SEAT TYPE] Scrolled button into view")
                            except Exception as scroll_exc:
                                debug.log(f"[KHAM SEAT TYPE] Scroll into view exception (non-critical): {scroll_exc}")

                            # Step 6.3: Get box model for precise click coordinates
                            try:
                                box_model = await tab.send(cdp.dom.get_box_model(node_id=node_id))
                                debug.log(f"[KHAM SEAT TYPE] Box model result: {type(box_model)}")

                                if box_model and hasattr(box_model, 'content') and box_model.content:
                                    quad = box_model.content
                                    # Calculate center coordinates from quad (8 values: [x1, y1, x2, y2, x3, y3, x4, y4])
                                    center_x = (quad[0] + quad[2] + quad[4] + quad[6]) / 4.0
                                    center_y = (quad[1] + quad[3] + quad[5] + quad[7]) / 4.0

                                    debug.log(f"[KHAM SEAT TYPE] Box model center: ({center_x:.1f}, {center_y:.1f})")

                                    # Step 6.4: The click itself is done by the JavaScript click below;
                                    # the box model center is only logged
                                    debug.log(f"[KHAM SEAT TYPE] Using JavaScript click (CDP input unavailable)")
                                else:
                                    debug.log(f"[KHAM SEAT TYPE] Failed to get box model content: {box_model}")
                                    debug.log("[KHAM SEAT TYPE] Falling back to JavaScript click...")

                            except Exception as box_exc:
                                debug.log(f"[KHAM SEAT TYPE] Box model exception: {box_exc}")
                        else:
                            debug.log(f"[KHAM SEAT TYPE] Failed to convert backend_node_id: push_result={push_result}")

                    except Exception as cdp_exc:
                        debug.log(f"[KHAM SEAT TYPE] CDP operation error: {cdp_exc}")
                else:
                    debug.log(f"[KHAM SEAT TYPE] backend_node_id is None, using JavaScript fallback")

                # Click the matched button with JavaScript (the only click path)
                if not is_seat_type_assigned:
                    try:
                        debug.log(f"[KHAM SEAT TYPE] Attempting JavaScript fallback click")
                        result = await tab.evaluate('''
                            (function() {
                                const buttons = document.querySelectorAll('button[onclick*="setType"]');
                                for (let btn of buttons) {
                                    if (btn.textContent.includes(%s)) {
                                        btn.click();
                                        return true;
                                    }
                                }
                                return false;
                            })();
                        ''' % json.dumps(button_text))

                        if isinstance(result, list) and len(result) == 2:
                            is_seat_type_assigned = result[1].get('value', False) if isinstance(result[1], dict) else result
                        else:
                            is_seat_type_assigned = result

                        if is_seat_type_assigned:
                            debug.log(f"[KHAM SEAT TYPE] JavaScript fallback click succeeded")
                        else:
                            debug.log(f"[KHAM SEAT TYPE] JavaScript fallback click failed")
                    except Exception as js_exc:
                        debug.log(f"[KHAM SEAT TYPE] JavaScript fallback exception: {js_exc}")

            except Exception as click_exc:
                debug.log(f"[KHAM SEAT TYPE] CDP click exception: {click_exc}")

    except Exception as exc:
        debug.log(f"[ERROR] KHAM seat type selection error: {exc}")
        import traceback
        if debug.enabled:
            traceback.print_exc()

    debug.log(f"[KHAM SEAT TYPE] Assignment result: {is_seat_type_assigned}")

    return is_seat_type_assigned

async def nodriver_kham_seat_auto_select(tab, config_dict, rwd=False, court=False):
    """
    rwd=True: a 中職 RWD seat map, whose free seats carry no 'empty' class
    (see CONST_UTK_RWD_EMPTY_SEAT_IMG); everything else is shared.
    court=True: a basketball seat map (CONST_UTK_RWD_COURT_SITES); in a row,
    take the seats on the side facing the court centre line.

    寬宏售票 - 自動選擇座位，優化策略：舞台方向智慧選座
    HTML structure:
    - Stage direction: <div class="stageDirection topright/topleft/downright/downleft/top/down/left/right">
    - Available seats: <table id="TBL"><td class="empty up/down/left/right" title="2樓黃2D區-3排-14號">
    - Sold seats: <td class="people up/down/left/right">

    舞台方向邏輯：
    - up: 座位圖上越上方的排越前
    - down: 座位圖上越下方的排越前（依畫面位置，不看排號：中信特攻的排號由球場往上遞增）
    - up/down 同一排內：籃球（court=True）依票區在場館圖的左右位置，選靠球場中線那一側；
      其他選第一段連續座位，不連續時從空位清單中間取
    - left: 座位號越小越前，每列選中間排
    - right: 座位號越大越前，每列選中間排
    - topright/topleft/downright/downleft: 組合方向，優先處理主要方向
    """
    is_seat_assigned = False
    ticket_number = config_dict["ticket_number"]
    allow_non_adjacent = config_dict["advanced"]["disable_adjacent_seat"]
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)

    try:
        # 使用純 JavaScript 執行全部邏輯：偵測方向 -> 分組 -> 排序 -> 選擇 -> 點擊
        import json
        result = await tab.evaluate(f'''
            (function() {{
                const ticketNumber = {ticket_number};
                const allowNonAdjacent = {json.dumps(allow_non_adjacent)};
                const showDebug = {json.dumps(show_debug)};
                const rwdSeat = {json.dumps(bool(rwd))};
                const rwdEmptyImg = {json.dumps(CONST_UTK_RWD_EMPTY_SEAT_IMG)};
                const courtSeat = {json.dumps(bool(court))};
                const centreBand = {json.dumps(CONST_UTK_RWD_COURT_CENTRE_BAND)};

                function isEmptySeat(td) {{
                    if (td.classList.contains('empty')) return true;
                    return rwdSeat && td.hasAttribute('title') &&
                        (td.style.backgroundImage || '').indexOf(rwdEmptyImg) >= 0;
                }}

                // Step 0: Detect stage direction
                const stageDiv = document.querySelector('.stageDirection');
                let stageDirection = 'up'; // default: stage at top
                if (stageDiv) {{
                    const classList = stageDiv.classList;
                    if (classList.contains('topright')) stageDirection = 'up';       // topright -> up (主要方向)
                    else if (classList.contains('topleft')) stageDirection = 'up';   // topleft -> up (主要方向)
                    else if (classList.contains('downright')) stageDirection = 'down';
                    else if (classList.contains('downleft')) stageDirection = 'down';
                    else if (classList.contains('top')) stageDirection = 'up';
                    else if (classList.contains('down')) stageDirection = 'down';
                    else if (classList.contains('left')) stageDirection = 'left';
                    else if (classList.contains('right')) stageDirection = 'right';
                }}

                if (showDebug) {{
                    console.log('[KHAM SEAT] Stage direction: ' + stageDirection);
                }}

                // Row labels seen on kham: "17排", "H排", and "B31排" (a letter
                // prefix on a numbered row, 6樓包廂 at 台北國際會議中心). Letter-only and
                // number-only rows keep their old values (H -> 8, 17 -> 17); a
                // prefixed row sorts as a block per letter (B31 -> 2031).
                function parseRowNum(rowText) {{
                    const m = rowText.match(/([A-Z]*)(\\d*)排/);
                    if (!m || (!m[1] && !m[2])) return NaN;
                    let letters = 0;
                    for (let i = 0; i < m[1].length; i++) {{
                        letters = letters * 26 + (m[1].charCodeAt(i) - 64);
                    }}
                    return m[2] ? letters * 1000 + parseInt(m[2]) : letters;
                }}

                // Step 1: Find all available seats with REAL DOM positions
                // Important: Use real TD column index, not filtered array index
                // This correctly handles spacer TDs (<td>&nbsp;</td>) that represent aisles/separators
                const allTableRows = document.querySelectorAll('table#TBL tr');
                let totalAvailableSeats = 0;

                // First pass: count available seats
                Array.from(allTableRows).forEach(tr => {{
                    const allTds = tr.children;
                    for (let colIndex = 0; colIndex < allTds.length; colIndex++) {{
                        if (isEmptySeat(allTds[colIndex])) {{
                            totalAvailableSeats++;
                        }}
                    }}
                }});

                if (showDebug) {{
                    console.log('[KHAM SEAT] Found ' + totalAvailableSeats + ' available seats');
                }}

                if (totalAvailableSeats < ticketNumber) {{
                    return {{ success: false, found: totalAvailableSeats, selected: 0, direction: stageDirection }};
                }}

                const selectedSeats = [];
                let usedFallback = false;
                let centreSide = null; // court maps: side of the row facing the centre line

                // Step 2-4: Group, sort and select based on stage direction
                if (stageDirection === 'up' || stageDirection === 'down') {{
                    // GROUP BY ROW: For top/bottom stages
                    const rows = {{}};
                    // Map position (table row index) of each row label: the
                    // labels can run either way (中信特攻: I排 drawn above E排
                    // with the court below), so front/back follows the map.
                    const rowPos = {{}};

                    // Second pass: collect seats with REAL DOM column index
                    Array.from(allTableRows).forEach((tr, trIndex) => {{
                        const allTds = tr.children;
                        for (let colIndex = 0; colIndex < allTds.length; colIndex++) {{
                            const seat = allTds[colIndex];
                            if (isEmptySeat(seat)) {{
                                const title = seat.getAttribute('title');
                                if (title && title.includes('排') && title.includes('號')) {{
                                    const parts = title.split('-');
                                    if (parts.length >= 3) {{
                                        const rowNum = parseRowNum(parts[1]); // e.g. "H排", "17排", "B31排"
                                        const seatNum = parseInt(parts[2].replace('號', ''));
                                        if (!isNaN(rowNum) && !isNaN(seatNum)) {{
                                            if (!rows[rowNum]) rows[rowNum] = [];
                                            if (!(rowNum in rowPos)) rowPos[rowNum] = trIndex;
                                            // CRITICAL: Use REAL colIndex as domIndex, not filtered array index
                                            rows[rowNum].push({{ elem: seat, num: seatNum, title: title, domIndex: colIndex,
                                                mid: (allTds.length - 1) / 2 }});
                                        }}
                                    }}
                                }}
                            }}
                        }}
                    }});

                    // Basketball: the seat page carries the venue map, drawn the
                    // same way up as the seat map. A section left of the map's
                    // middle has its central seats on the right of its rows.
                    function courtCentreSide() {{
                        const input = document.querySelector('#PRICE_AREA_ID');
                        const areaId = (input && input.value) ||
                            new URLSearchParams(location.search).get('PERFORMANCE_PRICE_AREA_ID');
                        if (!areaId) return 'middle';
                        const all = [];
                        const mine = [];
                        document.querySelectorAll('map area[coords]').forEach(area => {{
                            const xs = area.getAttribute('coords').split(',')
                                .filter((_, i) => i % 2 === 0).map(Number);
                            if (xs.length === 0 || xs.some(x => !isFinite(x))) return;
                            all.push(...xs);
                            if ((area.getAttribute('href') || '').indexOf("'" + areaId + "'") >= 0) mine.push(...xs);
                        }});
                        if (mine.length === 0) return 'middle';
                        const lo = Math.min(...all);
                        const hi = Math.max(...all);
                        if (!(hi > lo)) return 'middle';
                        const ratio = (mine.reduce((t, x) => t + x, 0) / mine.length - lo) / (hi - lo);
                        if (Math.abs(ratio - 0.5) < centreBand) return 'middle';
                        return ratio < 0.5 ? 'right' : 'left';
                    }}
                    centreSide = courtSeat ? courtCentreSide() : null;
                    // Lower is more central.
                    function centreDistance(seat) {{
                        if (centreSide === 'right') return -seat.domIndex;
                        if (centreSide === 'left') return seat.domIndex;
                        return Math.abs(seat.domIndex - seat.mid);
                    }}

                    function pickRun(rowSeats) {{
                        // Adjacent seats in DOM order; court: the run nearest the centre line.
                        const runs = [];
                        for (let s = 0; s <= rowSeats.length - ticketNumber; s++) {{
                            let continuous = true;
                            for (let i = 0; i < ticketNumber - 1; i++) {{
                                if (rowSeats[s + i + 1].domIndex - rowSeats[s + i].domIndex > 1) {{
                                    continuous = false;
                                    break;
                                }}
                            }}
                            if (!continuous) continue;
                            const run = rowSeats.slice(s, s + ticketNumber);
                            if (!centreSide) return run;
                            runs.push(run);
                        }}
                        if (runs.length === 0) return null;
                        const total = (run) => run.reduce((t, seat) => t + centreDistance(seat), 0);
                        return runs.reduce((best, run) => total(run) < total(best) ? run : best);
                    }}

                    function pickSpread(rowSeats, limit) {{
                        // Non-adjacent seats; court: nearest the centre line, else from the middle of the list.
                        if (centreSide) return [...rowSeats].sort((a, b) => centreDistance(a) - centreDistance(b)).slice(0, limit);
                        const startIdx = Math.max(0, Math.floor((rowSeats.length - ticketNumber) / 2));
                        return rowSeats.slice(startIdx, startIdx + limit);
                    }}

                    // Sort rows by stage direction: rows drawn nearest the stage first
                    const sortedRows = Object.entries(rows).sort((a, b) => stageDirection === 'up'
                        ? rowPos[a[0]] - rowPos[b[0]]    // stage at top: topmost row first
                        : rowPos[b[0]] - rowPos[a[0]]);  // stage at bottom: lowest row first

                    // Select seats from front rows
                    for (const [rowNum, rowSeats] of sortedRows) {{
                        // Sort by DOM order (domIndex) to maintain continuity
                        rowSeats.sort((a, b) => a.domIndex - b.domIndex);
                        if (allowNonAdjacent) {{
                            selectedSeats.push(...pickSpread(rowSeats, ticketNumber - selectedSeats.length));
                        }} else {{
                            const run = pickRun(rowSeats);
                            if (run) selectedSeats.push(...run);
                        }}
                        if (selectedSeats.length >= ticketNumber) break;
                    }}

                    // Non-adjacent fallback: adjacent mode found 0 seats but seats exist
                    if (!allowNonAdjacent && selectedSeats.length < ticketNumber) {{
                        for (const [rowNum, rowSeats] of sortedRows) {{
                            rowSeats.sort((a, b) => a.domIndex - b.domIndex);
                            selectedSeats.push(...pickSpread(rowSeats, ticketNumber - selectedSeats.length));
                            if (selectedSeats.length >= ticketNumber) break;
                        }}
                        if (selectedSeats.length >= ticketNumber) usedFallback = true;
                    }}

                }} else if (stageDirection === 'left' || stageDirection === 'right') {{
                    // GROUP BY SEAT NUMBER (column): For left/right stages
                    const columns = {{}};

                    // Collect seats with REAL DOM row index (for vertical continuity check)
                    let rowIndexInTable = 0;
                    Array.from(allTableRows).forEach(tr => {{
                        const allTds = tr.children;
                        for (let colIndex = 0; colIndex < allTds.length; colIndex++) {{
                            const seat = allTds[colIndex];
                            if (isEmptySeat(seat)) {{
                                const title = seat.getAttribute('title');
                                if (title && title.includes('排') && title.includes('號')) {{
                                    const parts = title.split('-');
                                    if (parts.length >= 3) {{
                                        const rowNum = parseRowNum(parts[1]); // e.g. "H排", "17排", "B31排"
                                        const seatNum = parseInt(parts[2].replace('號', ''));
                                        if (!isNaN(rowNum) && !isNaN(seatNum)) {{
                                            if (!columns[seatNum]) columns[seatNum] = [];
                                            // CRITICAL: Use real rowIndexInTable as domIndex for vertical continuity
                                            columns[seatNum].push({{ elem: seat, rowNum: rowNum, title: title, domIndex: rowIndexInTable }});
                                        }}
                                    }}
                                }}
                            }}
                        }}
                        rowIndexInTable++;
                    }});

                    // Sort columns by stage direction
                    let sortedColumns;
                    if (stageDirection === 'left') {{
                        // Stage at left: smaller seat number = closer to stage
                        sortedColumns = Object.entries(columns).sort((a, b) => parseInt(a[0]) - parseInt(b[0]));
                    }} else {{
                        // Stage at right: larger seat number = closer to stage
                        sortedColumns = Object.entries(columns).sort((a, b) => parseInt(b[0]) - parseInt(a[0]));
                    }}

                    // Select seats from front columns
                    for (const [seatNum, columnSeats] of sortedColumns) {{
                        // Sort by DOM order (domIndex) to maintain continuity
                        columnSeats.sort((a, b) => a.domIndex - b.domIndex);
                        const rowCount = columnSeats.length;

                        if (allowNonAdjacent) {{
                            // Non-adjacent mode: select from middle rows of column
                            const startIdx = Math.max(0, Math.floor((rowCount - ticketNumber) / 2));
                            for (let i = 0; i < Math.min(ticketNumber, rowCount); i++) {{
                                if (startIdx + i < columnSeats.length) {{
                                    selectedSeats.push(columnSeats[startIdx + i]);
                                    if (selectedSeats.length >= ticketNumber) break;
                                }}
                            }}
                        }} else {{
                            // Adjacent mode: find continuous rows in DOM order (not by row number)
                            for (let startIdx = 0; startIdx <= columnSeats.length - ticketNumber; startIdx++) {{
                                let continuous = true;
                                for (let i = 0; i < ticketNumber - 1; i++) {{
                                    const currentDomIdx = columnSeats[startIdx + i].domIndex;
                                    const nextDomIdx = columnSeats[startIdx + i + 1].domIndex;
                                    const domGap = nextDomIdx - currentDomIdx;
                                    if (domGap > 1) {{
                                        // Seats are not adjacent in DOM
                                        continuous = false;
                                        break;
                                    }}
                                }}

                                if (continuous) {{
                                    for (let i = 0; i < ticketNumber; i++) {{
                                        selectedSeats.push(columnSeats[startIdx + i]);
                                    }}
                                    break;
                                }}
                            }}
                        }}

                        if (selectedSeats.length >= ticketNumber) break;
                    }}

                    // Non-adjacent fallback: adjacent mode found 0 seats but seats exist
                    if (!allowNonAdjacent && selectedSeats.length < ticketNumber) {{
                        for (const [seatNum, columnSeats] of sortedColumns) {{
                            columnSeats.sort((a, b) => a.domIndex - b.domIndex);
                            const rowCount = columnSeats.length;
                            const startIdx = Math.max(0, Math.floor((rowCount - ticketNumber) / 2));
                            for (let i = 0; i < rowCount; i++) {{
                                if (startIdx + i < columnSeats.length) {{
                                    selectedSeats.push(columnSeats[startIdx + i]);
                                    if (selectedSeats.length >= ticketNumber) break;
                                }}
                            }}
                            if (selectedSeats.length >= ticketNumber) break;
                        }}
                        if (selectedSeats.length >= ticketNumber) usedFallback = true;
                    }}
                }}

                // Step 5: Click selected seats
                let clickedCount = 0;
                const clickedTitles = [];
                for (const seat of selectedSeats.slice(0, ticketNumber)) {{
                    // 寬宏座位點擊後會改變 class（empty -> 其他狀態）
                    seat.elem.click();
                    clickedCount++;
                    clickedTitles.push(seat.title);
                }}

                return {{
                    success: clickedCount > 0,
                    found: totalAvailableSeats,
                    selected: clickedCount,
                    titles: clickedTitles,
                    direction: stageDirection,
                    usedFallback: usedFallback,
                    centreSide: centreSide
                }};
            }})();
        ''')

        # 轉換 CDP 格式為 Python dict
        result_dict = {}
        if isinstance(result, list):
            for item in result:
                if isinstance(item, list) and len(item) == 2:
                    key = item[0]
                    val_obj = item[1]
                    if isinstance(val_obj, dict) and 'value' in val_obj:
                        value = val_obj['value']
                        # 處理陣列類型
                        if val_obj.get('type') == 'array' and isinstance(value, list):
                            result_dict[key] = [
                                v.get('value') if isinstance(v, dict) else v
                                for v in value
                            ]
                        else:
                            result_dict[key] = value
        elif isinstance(result, dict):
            result_dict = result

        is_seat_assigned = result_dict.get('success', False)

        if result_dict.get('usedFallback'):
            debug.log("[KHAM SEAT] Adjacent seats not available, used non-adjacent fallback")

        if debug.enabled:
            stage_dir = result_dict.get('direction', 'unknown')
            debug.log(f"[KHAM SEAT] Stage direction: {stage_dir}")
            if result_dict.get('centreSide'):
                debug.log(f"[KHAM SEAT] Court centre line is on the {result_dict['centreSide']} of the rows")
            debug.log(f"[KHAM SEAT] Found {result_dict.get('found', 0)} available seats")
            debug.log(f"[KHAM SEAT] Selected {result_dict.get('selected', 0)}/{ticket_number} seats")
            if result_dict.get('titles'):
                for title in result_dict['titles']:
                    debug.log(f"[SUCCESS] Selected seat: {title}")

    except Exception as exc:
        debug.log(f"[ERROR] KHAM seat selection error: {exc}")
        import traceback
        if debug.enabled:
            traceback.print_exc()

    return is_seat_assigned

# 追蹤每個票區的刷新次數：{area_key: reload_count}
KHAM_SEAT_RELOAD_TRACKER = {}

def clear_kham_seat_reload_tracker(url):
    """清除指定票區或網址的刷新次數記錄"""
    global KHAM_SEAT_RELOAD_TRACKER
    try:
        import urllib.parse
        parsed = urllib.parse.urlparse(str(url))
        params = urllib.parse.parse_qs(parsed.query)
        area_id = params.get("PERFORMANCE_PRICE_AREA_ID", [None])[0]
        if area_id:
            KHAM_SEAT_RELOAD_TRACKER.pop(area_id, None)
        KHAM_SEAT_RELOAD_TRACKER.pop(str(url), None)
    except Exception:
        pass

async def nodriver_kham_handle_seat_unavailable(tab, config_dict):
    """
    寬宏售票 UTK0205 座位頁面空位不足時的處理機制：
    1. 首次發現無位時：最多點擊「更新座位」(.btn-update / top.location.reload) 刷新一次。
    2. 刷新一次後仍無位時：返回票區列表（UTK0204）重新找其他位置。
    """
    global KHAM_SEAT_RELOAD_TRACKER
    debug = util.create_debug_logger(config_dict)

    current_url = str(tab.target.url) if tab and tab.target else ""
    area_key = current_url

    # 嘗試由網址取得 PERFORMANCE_PRICE_AREA_ID
    import urllib.parse
    try:
        parsed_url = urllib.parse.urlparse(current_url)
        params = urllib.parse.parse_qs(parsed_url.query)
        area_id = params.get("PERFORMANCE_PRICE_AREA_ID", [None])[0]
        if area_id:
            area_key = area_id
    except Exception:
        pass

    # 取得票區名稱以利記錄日誌
    area_name = ""
    try:
        name_res = await tab.evaluate('''
            (() => {
                const el = document.querySelector('#AREA_NAME');
                return el ? el.textContent.trim() : '';
            })()
        ''')
        parsed_name = util.parse_nodriver_result(name_res)
        if isinstance(parsed_name, str):
            area_name = parsed_name
    except Exception:
        pass

    area_display = f"「{area_name}」({area_key})" if area_name else f"({area_key})"
    reload_count = KHAM_SEAT_RELOAD_TRACKER.get(area_key, 0)

    if reload_count == 0:
        # 第一次發現空位不足：最多更新座位刷新一次
        KHAM_SEAT_RELOAD_TRACKER[area_key] = 1
        debug.log(f"[KHAM SEAT] 票區 {area_display} 可用空位不足，嘗試點擊「更新座位」刷新一次...")

        try:
            await tab.evaluate('''
                (() => {
                    const btnUpdate = document.querySelector('.btn-update, div[onclick*="reload"]');
                    if (btnUpdate) {
                        btnUpdate.click();
                        return { success: true, method: 'btn_click' };
                    }
                    if (typeof top !== 'undefined' && top.location) {
                        top.location.reload();
                        return { success: true, method: 'top_reload' };
                    }
                    window.location.reload();
                    return { success: true, method: 'window_reload' };
                })()
            ''')
        except Exception as exc:
            debug.log(f"[KHAM SEAT] 更新座位失敗: {exc}")

        # Floor the wait as the area page does: a seat map read before the
        # reload finishes is empty and would abandon an area that has seats.
        reload_interval = util.get_reload_interval(config_dict, default=0.1)
        wait_sec = max(reload_interval, CONST_KHAM_RELOAD_SETTLE)
        await asyncio_sleep_with_pause_check(wait_sec)
        return True

    else:
        # 刷新一次後依然無位：切換票區重新尋找其他位置
        KHAM_SEAT_RELOAD_TRACKER.pop(area_key, None)
        debug.log(f"[KHAM SEAT] 票區 {area_display} 刷新一次後仍無空位，返回票區列表重新找其他位置...")

        try:
            # The 切換票區 button calls showPic(), which only returns to the
            # previous page on some events; elsewhere it just opens the area
            # map over the same seat page, and the next round lands on the same
            # area again (seen 2026-09-24, 6樓包廂). Go back to the area list
            # (UTK0204) the way showPic does, so area selection picks again
            # under the user's area keywords. Without history, fall back to it.
            await tab.evaluate('''
                (() => {
                    if (window.history.length > 1) {
                        top.history.back();
                        return 'history_back';
                    }
                    if (typeof showPic === 'function') {
                        showPic();
                        return 'showPic';
                    }
                    return 'none';
                })()
            ''')
        except Exception as exc:
            debug.log(f"[KHAM SEAT] 點擊切換票區失敗: {exc}")

        await asyncio_sleep_with_pause_check(0.8)
        return True

async def _kham_seat_map_loaded(tab):
    """True once #TBL has been parsed and holds seat cells.

    A seat map that is still parsing reads as "no seats", the same as a full
    one. Only a parsed map that still yields no seats should reach
    nodriver_kham_handle_seat_unavailable.
    """
    try:
        result = await tab.evaluate('''
            (() => document.readyState !== 'loading' &&
                   document.querySelectorAll('table#TBL td').length > 0)()
        ''')
        return result is True
    except Exception:
        return False

async def nodriver_kham_seat_main(tab, config_dict, ocr, domain_name):
    """
    寬宏售票座位選擇主流程：票別選擇 -> 座位選擇 -> 驗證碼 -> 提交
    UTK0205 頁面處理
    """
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)
    ticket_number = config_dict["ticket_number"]

    # Step 0: Check if seats are already selected (avoid duplicate selection)
    already_selected_count = 0
    try:
        check_result = await tab.evaluate('''
            (() => {
                const selectedSeats = document.querySelectorAll('#TBL td[style*="icon_chair_select"]');
                return selectedSeats.length;
            })()
        ''')
        if isinstance(check_result, int):
            already_selected_count = check_result
        elif isinstance(check_result, dict):
            already_selected_count = check_result.get('value', 0)

        debug.log(f"[KHAM SEAT] Already selected seats: {already_selected_count}")
    except Exception as exc:
        debug.log(f"[KHAM SEAT] Error checking selected seats: {exc}")

    # If already selected enough seats, skip seat selection and go to submit
    if already_selected_count >= ticket_number:
        debug.log(f"[KHAM SEAT] Already have {already_selected_count} seats (need {ticket_number}), skipping to submit")
        is_seat_type_assigned = True
        is_seat_assigned = True
        clear_kham_seat_reload_tracker(tab.target.url)
    else:
        # Step 1: Select seat type
        area_keyword = config_dict["area_auto_select"]["area_keyword"].strip()
        is_seat_type_assigned = await nodriver_kham_seat_type_auto_select(
            tab, config_dict, area_keyword
        )

        # Step 2: Select seats
        is_seat_assigned = False
        if is_seat_type_assigned:
            is_seat_assigned = await nodriver_kham_seat_auto_select(
                tab, config_dict, rwd=is_utk_rwd_url(domain_name),
                court=is_utk_rwd_court_url(tab.target.url))

        if not is_seat_assigned:
            # Refresh-then-switch-area only for a loaded page whose area cannot
            # be bought; no seat type buttons or #TBL still parsing means
            # mid-load, so retry next pass. UDN is excluded: the handler's
            # selectors and history.back() fallback were only verified on kham.
            types_exhausted = _state.get("kham_seat_types_exhausted", False)
            page_ready = types_exhausted or (
                is_seat_type_assigned and await _kham_seat_map_loaded(tab))
            if 'udnfunlife' not in domain_name and page_ready:
                await nodriver_kham_handle_seat_unavailable(tab, config_dict)
            return False
        else:
            clear_kham_seat_reload_tracker(tab.target.url)

    # Step 3: Handle captcha (reuse KHAM OCR)
    is_captcha_sent = False
    if is_seat_assigned and config_dict["ocr_captcha"]["enable"]:
        try:
            # Find captcha input field
            captcha_input = await tab.query_selector('input#CHK')
            debug.log(f"[KHAM SEAT] Captcha input found: {captcha_input is not None}")
            if captcha_input:
                model_name = "UTK0205"
                is_captcha_sent = await nodriver_kham_captcha(
                    tab, config_dict, ocr, model_name
                )
                debug.log(f"[KHAM SEAT] is_captcha_sent: {is_captcha_sent}")
        except Exception as exc:
            debug.log(f"[ERROR] KHAM captcha processing error: {exc}")

    # Step 4: Submit order with improved dialog handling and URL tracking
    is_submit_success = False
    if (is_seat_assigned and (not config_dict["ocr_captcha"]["enable"] or is_captcha_sent)
            and not await _kham_leave_submit_to_user(tab, config_dict)):
        try:
            # Baseline for the transition check below, taken before the click:
            # kham often redirects to UTK0206 while the reply dialog is still
            # being polled, and a baseline read after that never sees a change.
            pre_submit_url = tab.target.url

            # 4.1: Click submit button - UTK0205 uses addShoppingCart() function
            result = await tab.evaluate('''
                (function() {
                    // Method 1: Try calling addShoppingCart() directly (most reliable)
                    if (typeof addShoppingCart === 'function') {
                        addShoppingCart();
                        return true;
                    }
                    // Method 2: Find button inside the addcart anchor
                    const addcartBtn = document.querySelector('a#addcart button');
                    if (addcartBtn && !addcartBtn.disabled) {
                        addcartBtn.click();
                        return true;
                    }
                    // Method 3: Find button with onclick containing addShoppingCart
                    const btnWithOnclick = document.querySelector('button[onclick*="addShoppingCart"]');
                    if (btnWithOnclick && !btnWithOnclick.disabled) {
                        btnWithOnclick.click();
                        return true;
                    }
                    // Method 4: Legacy selector for other KHAM pages
                    const button = document.querySelector('button.sumitButton');
                    if (button && !button.disabled) {
                        button.click();
                        return true;
                    }
                    return false;
                })();
            ''')

            # Convert CDP format (boolean)
            if isinstance(result, list) and len(result) == 2:
                is_submit_success = result[1].get('value', False) if isinstance(result[1], dict) else result
            else:
                is_submit_success = result

            if is_submit_success:
                debug.log("[KHAM SUBMIT] Add-to-cart clicked, reading the reply dialog")

                # 4.2: Classify the reply. UTK0205 adds to cart over AJAX and kham
                # answers with JavaScript that either redirects to UTK0206 or opens
                # a dialog; same helper as the two submit paths in nodriver_kham_main.
                dialog_result = await _handle_post_submit_dialog(tab, config_dict)

                if dialog_result == "error":
                    # The helper cleared the captcha and kham issued a new image;
                    # end the round so the next pass re-runs OCR right away.
                    is_submit_success = False
                    debug.log("[KHAM SUBMIT] Submit refused; captcha cleared, "
                              "retrying on the next round")
                else:
                    # 4.3: Always check for page transition (fallback) - regardless of dialog detection
                    # This is more reliable than waiting for dialog to close
                    debug.log("[KHAM SUBMIT] Checking for page transition (fallback)...")

                    debug.log(f"[KHAM SUBMIT] URL before submit: {pre_submit_url}")

                    # Check if URL changed (maximum 15 seconds wait - more generous fallback)
                    url_changed = False
                    for i in range(30):  # 30 attempts * 0.5s = 15 seconds (extended from 10s)
                        new_url = tab.target.url
                        if new_url != pre_submit_url:
                            debug.log(f"[KHAM SUBMIT] Page transitioned successfully")
                            debug.log(f"[KHAM SUBMIT] New URL: {new_url}")
                            url_changed = True
                            break
                        await tab.sleep(0.5)

                    if not url_changed:
                        debug.log("[KHAM SUBMIT] URL did not change after submit")
                        debug.log("[KHAM SUBMIT] Note: KHAM may not auto-redirect - this may be normal")
                        debug.log("[KHAM SUBMIT] Proceeding anyway as submit button was clicked")

                    # 4.4: Play sound if enabled
                    if config_dict["advanced"]["play_sound"]["order"]:
                        play_sound_while_ordering(config_dict)

        except Exception as exc:
            debug.log(f"[ERROR] KHAM submit exception: {exc}")
            # Fallback: use JavaScript to force submit
            try:
                await tab.evaluate('addShoppingCart();')
                is_submit_success = True
                if config_dict["advanced"]["play_sound"]["order"]:
                    play_sound_while_ordering(config_dict)
                debug.log("[KHAM SUBMIT] Submitted via fallback method")
            except Exception as exc2:
                debug.log(f"[ERROR] KHAM fallback submit error: {exc2}")

    debug.log(f"[KHAM SEAT MAIN] Type:{is_seat_type_assigned} "
          f"Seat:{is_seat_assigned} Submit:{is_submit_success}")

    return is_submit_success

# ====================================================================================
# UDN Platform Seat Selection (Feature 010: UDN seat auto select)
# UTK0204 page combines area selection and seat map on the same page
# ====================================================================================

async def _udn_read_message(tab):
    """The notice now shown by the site: {"text", "buttons"}, or None."""
    try:
        message = await tab.evaluate(CONST_UDN_MESSAGE_JS)
    except Exception:
        return None
    return message if isinstance(message, dict) and message.get("text") else None


async def _udn_close_message(tab):
    """Close a one-button notice and return its text, "" when there is none.

    A 是/否 question is left open: answering it is the user's decision.
    """
    message = await _udn_read_message(tab)
    if not message or message.get("buttons") != 1:
        return ""
    try:
        await tab.evaluate("""
            (() => {
                const dialog = document.querySelector('#dialog-message').closest('.ui-dialog');
                dialog.querySelector('.ui-dialog-buttonset button').click();
            })()
        """)
    except Exception:
        return ""
    return message["text"]


async def _udn_wait_for_message(tab, seconds):
    """Wait for the site to answer: its notice, or None once the page changes or
    the time is up."""
    start_url = tab.target.url
    for _ in range(int(seconds / 0.25)):
        await tab.sleep(0.25)
        if tab.target.url != start_url:
            return None
        message = await _udn_read_message(tab)
        if message:
            return message
    return None


async def _udn_page_load(tab):
    """Which load of the page is open, "" when it cannot be read.

    Only the load time of the page key: a change of #fragment alters the URL
    without leaving the page, and must not allow a second order.
    """
    state = await _kham_order_page_state(tab)
    return state["page"].rsplit("|", 1)[1] if state else ""


async def _udn_reload_after_refusal(tab, config_dict):
    """Close the site's notice and reload after the reload interval.

    Returns False when no one-button notice is open.
    """
    text = await _udn_close_message(tab)
    if not text:
        return False
    debug = util.create_debug_logger(config_dict)
    debug.log(f"[UDN] Site notice: {text}; reloading")
    interval = max(util.get_reload_interval(config_dict), CONST_KHAM_RELOAD_SETTLE)
    if await wait_before_reload(tab, interval, config_dict):
        await tab.reload()
        await tab.sleep(CONST_KHAM_RELOAD_SETTLE)
    return True


async def _udn_click_recaptcha(tab, debug):
    """Tick the reCAPTCHA box; the user finishes any picture challenge."""
    try:
        checkboxes = await tab.select_all('.recaptcha-checkbox-border', include_frames=True)
        if checkboxes:
            await checkboxes[0].click()
            debug.log("[UDN LOGIN] reCAPTCHA clicked via include_frames")
            return
    except Exception as exc:
        debug.log(f"[UDN LOGIN] include_frames method failed: {exc}")
    try:
        pos = await tab.evaluate("""
            (() => {
                const frame = document.querySelector('iframe[title*="reCAPTCHA"]');
                if (!frame) return null;
                frame.scrollIntoView({ block: 'center' });
                const rect = frame.getBoundingClientRect();
                return { x: rect.left + 27, y: rect.top + 30 };
            })()
        """)
        if isinstance(pos, dict):
            await tab.mouse_click(pos['x'], pos['y'])
            debug.log("[UDN LOGIN] reCAPTCHA clicked via mouse_click")
        else:
            debug.log("[UDN LOGIN] reCAPTCHA checkbox not found")
    except Exception as exc:
        debug.log(f"[UDN LOGIN] mouse_click method failed: {exc}")


async def _udn_login_state(tab, debug):
    try:
        state = await tab.evaluate(CONST_UDN_LOGIN_STATE_JS)
    except Exception as exc:
        debug.log(f"[UDN LOGIN] Login state check error: {exc}")
        return None
    return state if isinstance(state, dict) else None


async def _udn_fill_login_captcha(tab, ocr, debug):
    """Read the image captcha into its field; True when 4 characters went in."""
    image = await tab.evaluate(CONST_UDN_LOGIN_IMAGE_JS)
    if not image:
        return False
    answer = (ocr.classification(base64.b64decode(image.split(',')[1])) or "").strip()
    if len(answer) != CONST_KHAM_LOGIN_CAPTCHA_LENGTH:
        debug.log(f"[UDN LOGIN] Captcha read as {len(answer)} characters, asking for a new image")
        await tab.evaluate("document.querySelector('#masterlogin_chk_changed_pic').click()")
        return False
    await tab.evaluate(f"""
        (() => {{
            const field = document.querySelector('#MasterLogin_CHK');
            field.value = {json.dumps(answer)};
            field.dispatchEvent(new Event('input', {{ bubbles: true }}));
        }})()
    """)
    return True


async def _udn_submit_login(tab, loaded_at, debug):
    """Press 登入 once and wait for the answer. True when logged in.

    Only a wrong captcha is retried. Any other refusal (wrong password, locked
    account) stops automatic login, since repeating it could lock the account.
    """
    await tab.evaluate("doLogin()")
    refusal = ""
    for _ in range(int(CONST_UDN_LOGIN_WAIT / 0.25)):
        await tab.sleep(0.25)
        state = await _udn_login_state(tab, debug)
        if not state or state.get("loadedAt") != loaded_at:
            return False  # the page is changing; the next pass reads the result
        if state.get("loggedIn"):
            return True
        message = await _udn_read_message(tab)
        if message:
            refusal = message["text"]
            break

    tries = _state.get("udn_login_tries", 0) + 1
    _state["udn_login_tries"] = tries
    if (refusal and "驗證碼" not in refusal) or tries >= CONST_UDN_LOGIN_MAX_TRIES:
        _state["udn_login_stopped"] = True
        print(f"[UDN LOGIN] Automatic login stopped: {refusal or 'no answer from the site'}. "
              "Please log in by hand.")
        return False
    debug.log(f"[UDN LOGIN] Not accepted ({refusal or 'no answer'}), trying again")
    await _udn_close_message(tab)
    await tab.evaluate("document.querySelector('#MasterLogin_CHK').value = ''")
    return False


async def nodriver_udn_login(tab, config_dict, ocr):
    """Stage 2: log in through the UDN popup. True when already or now logged in.

    With OCR off, or with reCAPTCHA on the site, the account and password are
    filled in and the rest is left to the user.
    """
    debug = util.create_debug_logger(config_dict)
    state = await _udn_login_state(tab, debug)
    if not state:
        return False
    if state["loggedIn"]:
        _state["udn_login_tries"] = 0
        _state["udn_login_stopped"] = False
        return True

    account = config_dict["accounts"]["udn_account"]
    password = config_dict["accounts"]["udn_password"].strip()
    if len(account) <= 4 or _state.get("udn_login_stopped"):
        return False

    try:
        if not state["open"]:
            # Opening the popup also loads a new captcha image, so only once
            await tab.evaluate('if (typeof doLoginRWD === "function") doLoginRWD();')
            await tab.sleep(0.5)
        await tab.evaluate(f"""
            (() => {{
                const values = {json.dumps({"ID": account, "password": password})};
                for (const id in values) {{
                    const input = document.getElementById(id);
                    if (input && !input.value) {{
                        input.value = values[id];
                        input.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    }}
                }}
            }})()
        """)
        if state["recaptcha"]:
            await _udn_click_recaptcha(tab, debug)
            debug.log("[UDN LOGIN] Credentials filled, waiting for user to complete reCAPTCHA and login...")
            return False
        if not ocr or not config_dict["ocr_captcha"]["enable"] or not password:
            return False

        state = await _udn_login_state(tab, debug)
        # Text already in the field is the user typing
        if not state or not state["imageReady"] or state["captcha"]:
            return False
        if not await _udn_fill_login_captcha(tab, ocr, debug):
            return False
        return await _udn_submit_login(tab, state["loadedAt"], debug)
    except Exception as exc:
        debug.log(f"[UDN LOGIN] Login error: {exc}")
        return False


async def _udn_seat_state(tab):
    try:
        state = await tab.evaluate(CONST_UDN_SEAT_STATE_JS)
    except Exception:
        return None
    return state if isinstance(state, dict) else None


def _udn_pick_ticket_type(options, config_dict):
    """Value of the ticket type to buy: the first one an area keyword names,
    else the first one not excluded. None when every type is excluded."""
    usable = [o for o in options
              if not util.reset_row_text_if_match_keyword_exclude(config_dict, o["text"])]
    keywords = util.parse_keyword_string_to_array(
        config_dict["area_auto_select"]["area_keyword"].strip())
    for keyword in keywords:
        parts = [util.format_keyword_string(part) for part in keyword.split(' ')]
        for option in usable:
            if all(part in util.format_keyword_string(option["text"]) for part in parts):
                return option["value"]
    return usable[0]["value"] if usable else None


async def _udn_set_ticket_types(tab, config_dict):
    """Choose the type of every picked seat that has none yet. False when no
    type may be bought."""
    debug = util.create_debug_logger(config_dict)
    options = await tab.evaluate("""
        (() => {
            const select = document.querySelector('#seatType div[name="typeName"] select');
            return select ? Array.from(select.options).filter(o => o.value && !o.disabled)
                .map(o => ({ value: o.value, text: o.textContent.trim() })) : [];
        })()
    """)
    value = _udn_pick_ticket_type(options, config_dict) if isinstance(options, list) else None
    if not value:
        debug.log(f"[UDN SEAT] No ticket type to buy among {options}")
        return False
    unset = await tab.evaluate(f"""
        (() => {{
            const value = {json.dumps(value)};
            const selects = Array.from(document.querySelectorAll('#seatType div[name="typeName"] select'));
            selects.filter(s => !s.value).forEach(s => {{
                s.value = value;
                s.dispatchEvent(new Event('change', {{ bubbles: true }}));
            }});
            return selects.filter(s => !s.value).length;
        }})()
    """)
    return unset == 0


async def _udn_wait_added_to_cart(tab, config_dict):
    """After 加入購物車: True once the seats are in the cart or the page moved on."""
    debug = util.create_debug_logger(config_dict)
    start_url = tab.target.url
    for _ in range(int(CONST_UDN_CART_WAIT / 0.25)):
        await tab.sleep(0.25)
        if tab.target.url != start_url:
            return True
        state = await _udn_seat_state(tab)
        if state and state["inCart"] > 0:
            return True
        login = await _udn_login_state(tab, debug)
        if login and login["open"] and not login["loggedIn"]:
            # The site keeps the picked seats and adds them itself after login
            _state["udn_seat_wait_login"] = True
            return False
        if await _udn_read_message(tab):
            break
    # A reload shows the truth either way: seats in the cart are marked, and a
    # refused order needs the current seat map.
    if not await _udn_reload_after_refusal(tab, config_dict) and not await _udn_read_message(tab):
        debug.log("[UDN SEAT] No answer after add to cart, reloading")
        await tab.reload()
        await tab.sleep(CONST_KHAM_RELOAD_SETTLE)
    return False


async def nodriver_udn_seat_page_main(tab, config_dict, ocr):
    """UDN UTK0205: pick seats, then each seat's ticket type, then add to cart."""
    debug = util.create_debug_logger(config_dict)
    ticket_number = config_dict["ticket_number"]

    login = await _udn_login_state(tab, debug)
    if login and login["open"] and not login["loggedIn"]:
        await nodriver_udn_login(tab, config_dict, ocr)
        return False
    if _state.get("udn_seat_wait_login"):
        _state["udn_seat_wait_login"] = False
        if login and login["loggedIn"]:
            return await _udn_wait_added_to_cart(tab, config_dict)

    if await _kham_is_left_to_user(tab, config_dict):
        # Notices are the user's to read as well; only a filled cart is reported.
        state = await _udn_seat_state(tab)
        if not state or state["inCart"] == 0:
            return False

    message = await _udn_read_message(tab)
    if message and message["buttons"] != 1:
        return False
    await _udn_close_message(tab)

    state = await _udn_seat_state(tab)
    if not state or not await _kham_seat_map_loaded(tab):
        return False
    if state["inCart"] > 0:
        # Picking again here would buy twice
        if _state.get("udn_seat_in_cart_page") != tab.target.url:
            _state["udn_seat_in_cart_page"] = tab.target.url
            print("[UDN SEAT] Seats are in the cart. Please check out by hand.")
            if config_dict["advanced"]["play_sound"]["order"]:
                play_sound_while_ordering(config_dict)
        return True
    _state["udn_seat_in_cart_page"] = ""
    if 0 < state["limit"] < ticket_number:
        debug.log(f"[UDN SEAT] The site allows {state['limit']} per order, the ticket count is {ticket_number}")
        return False

    if state["selected"] == 0:
        if not await nodriver_kham_seat_auto_select(tab, config_dict):
            await nodriver_kham_handle_seat_unavailable(tab, config_dict)
            return False
        clear_kham_seat_reload_tracker(tab.target.url)
        # Seats in different rows raise a reminder; it does not undo the pick
        await tab.sleep(0.2)
        await _udn_close_message(tab)
        state = await _udn_seat_state(tab)
    if not state or state["selected"] < ticket_number:
        debug.log("[UDN SEAT] Fewer seats picked than wanted, waiting for the rest")
        return False

    if not await _udn_set_ticket_types(tab, config_dict):
        return False
    if await _kham_leave_submit_to_user(tab, config_dict):
        return False
    debug.log(f"[UDN SEAT] {state['selected']} seat(s) ready, adding to cart")
    await tab.evaluate("addShoppingCart()")
    return await _udn_wait_added_to_cart(tab, config_dict)


async def nodriver_udn_seat_auto_select(tab, config_dict):
    """
    UDN - UTK0204 座位自動選擇

    UDN 的 UTK0204 頁面同時包含區域選擇和座位地圖。
    點擊區域後，座位地圖會在同一頁面顯示。

    座位元素結構（透過 MCP 測試驗證）：
    - 選擇器：td[title*="排"]
    - 格式：{區域}-{排號}排-{座號}號（如：特B區-10排-19號）
    - 可選座位：background-image 包含 icon_chair_empty_1.gif
    - 已售座位：background-image 包含 icon_chair_sale_1.gif
    """
    is_seat_assigned = False
    ticket_number = config_dict["ticket_number"]
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)

    try:
        import json
        result = await tab.evaluate(f'''
            (function() {{
                const ticketNumber = {ticket_number};
                const showDebug = {json.dumps(show_debug)};

                // Step 1: Find all seat elements with title containing "排"
                const allSeats = document.querySelectorAll('td[title*="排"]');
                if (allSeats.length === 0) {{
                    if (showDebug) console.log('[UDN SEAT] No seat map found');
                    return {{ success: false, reason: 'no_seat_map', found: 0, selected: 0 }};
                }}

                // Step 2: Filter available seats by background image
                const availableSeats = [];
                allSeats.forEach(seat => {{
                    const style = seat.getAttribute('style') || '';
                    if (style.includes('icon_chair_empty_1.gif')) {{
                        const title = seat.getAttribute('title');
                        if (title && title.includes('排') && title.includes('號')) {{
                            // Parse seat info: {{區域}}-{{排號}}排-{{座號}}號
                            const parts = title.split('-');
                            if (parts.length >= 3) {{
                                const areaName = parts[0];
                                const rowMatch = parts[1].match(/(\\d+)排/);
                                const seatMatch = parts[2].match(/(\\d+)號/);
                                if (rowMatch && seatMatch) {{
                                    availableSeats.push({{
                                        element: seat,
                                        title: title,
                                        area: areaName,
                                        row: parseInt(rowMatch[1]),
                                        seat: parseInt(seatMatch[1])
                                    }});
                                }}
                            }}
                        }}
                    }}
                }});

                if (showDebug) {{
                    console.log('[UDN SEAT] Total seats: ' + allSeats.length);
                    console.log('[UDN SEAT] Available seats: ' + availableSeats.length);
                }}

                if (availableSeats.length === 0) {{
                    return {{ success: false, reason: 'no_available_seats', found: allSeats.length, selected: 0 }};
                }}

                if (availableSeats.length < ticketNumber) {{
                    return {{ success: false, reason: 'not_enough_seats', found: availableSeats.length, needed: ticketNumber, selected: 0 }};
                }}

                // Step 3: Sort by row (ascending) then by seat number (prefer middle)
                // Strategy: Front rows first, middle seats preferred
                availableSeats.sort((a, b) => {{
                    if (a.row !== b.row) return a.row - b.row;
                    // For same row, calculate distance from middle
                    // Assume middle seat is around 25 (based on typical venue layout)
                    const midSeat = 25;
                    const distA = Math.abs(a.seat - midSeat);
                    const distB = Math.abs(b.seat - midSeat);
                    return distA - distB;
                }});

                // Step 4: Select seats (up to ticketNumber)
                const selectedSeats = [];
                for (let i = 0; i < Math.min(ticketNumber, availableSeats.length); i++) {{
                    const seatInfo = availableSeats[i];
                    seatInfo.element.click();
                    selectedSeats.push(seatInfo.title);
                    if (showDebug) {{
                        console.log('[UDN SEAT] Clicked seat: ' + seatInfo.title);
                    }}
                }}

                return {{
                    success: true,
                    found: availableSeats.length,
                    selected: selectedSeats.length,
                    seats: selectedSeats
                }};
            }})();
        ''')

        if result and result.get('success'):
            is_seat_assigned = True
            debug.log(f"[UDN SEAT] Selected {result.get('selected')} seats: {result.get('seats')}")
        else:
            if debug.enabled:
                reason = result.get('reason', 'unknown') if result else 'no_result'
                debug.log(f"[UDN SEAT] Selection failed: {reason}")

    except Exception as exc:
        if debug.enabled:
            debug.log(f"[ERROR] UDN seat selection error: {exc}")
            import traceback
            traceback.print_exc()

    return is_seat_assigned

async def nodriver_udn_seat_select_ticket_type(tab, config_dict):
    """
    UDN - 選擇票種並加入購物車

    點擊座位後，頁面會顯示：
    1. 已選座位資訊（如：特B區-10排-19號）
    2. 票種選擇 combobox
    3. 「加入購物車 Add to Cart」按鈕
    """
    is_success = False
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)
    auto_submit = config_dict["ocr_captcha"]["force_submit"]

    try:
        import json
        result = await tab.evaluate(f'''
            (function() {{
                const showDebug = {json.dumps(show_debug)};
                const autoSubmit = {json.dumps(auto_submit)};

                // Step 1: Find ticket type combobox
                // UDN uses <select> element for ticket type selection
                const comboboxes = document.querySelectorAll('select');
                let ticketTypeSelect = null;

                for (const select of comboboxes) {{
                    const options = select.querySelectorAll('option');
                    for (const opt of options) {{
                        // Look for price pattern like "全票-NT$1,880"
                        if (opt.textContent.includes('NT$') || opt.textContent.includes('票')) {{
                            ticketTypeSelect = select;
                            break;
                        }}
                    }}
                    if (ticketTypeSelect) break;
                }}

                if (!ticketTypeSelect) {{
                    if (showDebug) console.log('[UDN TICKET] No ticket type select found');
                    return {{ success: false, reason: 'no_ticket_select' }};
                }}

                // Step 2: Select first valid ticket type (skip "請選擇" placeholder)
                const options = ticketTypeSelect.querySelectorAll('option');
                let selectedOption = null;
                for (const opt of options) {{
                    if (opt.textContent.includes('NT$') && !opt.textContent.includes('請選擇')) {{
                        opt.selected = true;
                        ticketTypeSelect.value = opt.value;
                        // Trigger change event
                        ticketTypeSelect.dispatchEvent(new Event('change', {{ bubbles: true }}));
                        selectedOption = opt.textContent;
                        break;
                    }}
                }}

                if (!selectedOption) {{
                    if (showDebug) console.log('[UDN TICKET] No valid ticket type option found');
                    return {{ success: false, reason: 'no_valid_option' }};
                }}

                if (showDebug) {{
                    console.log('[UDN TICKET] Selected ticket type: ' + selectedOption);
                }}

                // Step 3: Find and click "加入購物車" button
                const buttons = document.querySelectorAll('button, input[type="button"], input[type="submit"]');
                let addToCartBtn = null;
                for (const btn of buttons) {{
                    const text = btn.textContent || btn.value || '';
                    if (text.includes('加入購物車') || text.includes('Add to Cart')) {{
                        addToCartBtn = btn;
                        break;
                    }}
                }}

                if (!addToCartBtn) {{
                    if (showDebug) console.log('[UDN TICKET] No add to cart button found');
                    return {{ success: false, reason: 'no_cart_button', ticketType: selectedOption }};
                }}

                if (!autoSubmit) {{
                    return {{ success: false, reason: 'auto_submit_off', ticketType: selectedOption }};
                }}

                // Click the button
                addToCartBtn.click();
                if (showDebug) {{
                    console.log('[UDN TICKET] Clicked add to cart button');
                }}

                return {{
                    success: true,
                    ticketType: selectedOption,
                    buttonClicked: true
                }};
            }})();
        ''')

        if result and result.get('success'):
            is_success = True
            debug.log(f"[UDN TICKET] Added to cart: {result.get('ticketType')}")

            # Wait for dialog and dismiss it
            await tab.sleep(0.5)
            try:
                dialog_result = await tab.evaluate('''
                    (function() {
                        // Find dialog with "完成加入購物車" message
                        const dialogs = document.querySelectorAll('[role="dialog"], .ui-dialog');
                        for (const dialog of dialogs) {
                            const text = dialog.textContent || '';
                            if (text.includes('完成加入購物車') || text.includes('購物車')) {
                                // Find OK button
                                const buttons = dialog.querySelectorAll('button');
                                for (const btn of buttons) {
                                    const btnText = btn.textContent || '';
                                    if (btnText.includes('Ok') || btnText.includes('確定') || btnText === 'Ok') {
                                        btn.click();
                                        return { dismissed: true };
                                    }
                                }
                            }
                        }
                        return { dismissed: false };
                    })();
                ''')
                if dialog_result:
                    debug.log(f"[UDN TICKET] Dialog dismissed: {dialog_result.get('dismissed')}")
            except Exception as dialog_exc:
                debug.log(f"[UDN TICKET] Dialog dismiss error (may be normal): {dialog_exc}")

        else:
            if debug.enabled:
                reason = result.get('reason', 'unknown') if result else 'no_result'
                debug.log(f"[UDN TICKET] Failed: {reason}")
            if result and result.get('reason') == 'auto_submit_off':
                await _kham_leave_submit_to_user(tab, config_dict)

    except Exception as exc:
        if debug.enabled:
            debug.log(f"[ERROR] UDN ticket type selection error: {exc}")
            import traceback
            traceback.print_exc()

    return is_success

async def nodriver_udn_seat_main(tab, config_dict):
    """
    UDN UTK0204 座位選擇主流程

    流程（透過 MCP 測試驗證）：
    1. 偵測座位地圖是否存在
    2. 選擇可用座位
    3. 選擇票種
    4. 加入購物車
    5. 處理確認對話框

    Returns:
        bool: True if successfully added to cart
    """
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)
    is_success = False

    # Check if seat map is present
    try:
        seat_map_check_raw = await tab.evaluate('''
            (function() {
                const seats = document.querySelectorAll('td[title*="排"]');
                const availableSeats = Array.from(seats).filter(s => {
                    const style = s.getAttribute('style') || '';
                    return style.includes('icon_chair_empty_1.gif');
                });
                return {
                    hasSeatMap: seats.length > 0,
                    totalSeats: seats.length,
                    availableSeats: availableSeats.length
                };
            })();
        ''')
        seat_map_check = util.parse_nodriver_result(seat_map_check_raw)

        if not seat_map_check or not seat_map_check.get('hasSeatMap'):
            debug.log("[UDN SEAT MAIN] No seat map detected on this page")
            return False

        debug.log(f"[UDN SEAT MAIN] Seat map found: {seat_map_check.get('totalSeats')} total, "
              f"{seat_map_check.get('availableSeats')} available")

        if seat_map_check.get('availableSeats', 0) == 0:
            debug.log("[UDN SEAT MAIN] No available seats")
            return False

    except Exception as exc:
        debug.log(f"[UDN SEAT MAIN] Error checking seat map: {exc}")
        return False

    # Step 1: Select seats
    is_seat_selected = await nodriver_udn_seat_auto_select(tab, config_dict)

    if not is_seat_selected:
        debug.log("[UDN SEAT MAIN] Seat selection failed")
        return False

    # Wait for UI to update after seat selection
    await tab.sleep(0.3)

    # Step 2: Select ticket type and add to cart
    is_success = await nodriver_udn_seat_select_ticket_type(tab, config_dict)

    debug.log(f"[UDN SEAT MAIN] Result: seat_selected={is_seat_selected}, added_to_cart={is_success}")

    return is_success

async def nodriver_ticket_seat_type_auto_select(tab, config_dict, area_keyword_item):
    """
    年代售票 - 自動選擇票別 (UTK0205 座位選擇頁面)
    選擇票價類型，如原價、身障、陪同者等

    [TESTED] 已完整測試 - CDP DOMSnapshot 穿透驗證
    [TESTED] 已完整測試 - 排除關鍵字支援 (FR-022)
    [TESTED] 已完整測試 - 三層關鍵字匹配邏輯

    使用 CDP DOMSnapshot 穿透 DOM 結構，避免 JavaScript 載入時機問題
    """
    # 函數開始檢查暫停 [T004修正]
    if await check_and_handle_pause(config_dict):
        return False

    debug = util.create_debug_logger(config_dict)
    is_seat_type_assigned = False

    try:
        from zendriver import cdp

        # Step 1: Capture DOM snapshot
        debug.log("[TICKET SEAT TYPE] Capturing DOM snapshot...")

        documents, strings = await tab.send(cdp.dom_snapshot.capture_snapshot(
            computed_styles=[],
            include_dom_rects=True
        ))

        # Step 2: Search for ticket type buttons
        ticket_buttons = []

        if documents and len(documents) > 0:
            document_snapshot = documents[0]
            nodes = document_snapshot.nodes

            # Extract node information
            node_names = [strings[i] for i in nodes.node_name]
            node_values = [strings[i] if i >= 0 else '' for i in nodes.node_value]
            attributes_list = nodes.attributes
            backend_node_ids = list(nodes.backend_node_id)

            debug.log(f"[TICKET SEAT TYPE] Total nodes in snapshot: {len(node_names)}")

            # Step 3: Search for buttons with setType onclick
            for i, node_name in enumerate(node_names):
                if node_name.upper() == 'BUTTON':
                    # Parse attributes
                    attrs = {}
                    if i < len(attributes_list):
                        attr_indices = attributes_list[i]
                        for j in range(0, len(attr_indices), 2):
                            if j + 1 < len(attr_indices):
                                key = strings[attr_indices[j]]
                                val = strings[attr_indices[j + 1]]
                                attrs[key] = val

                    # Check if this is a ticket type button (onclick contains setType)
                    onclick = attrs.get('onclick', '')
                    button_class = attrs.get('class', '')
                    button_disabled = 'disabled' in attrs

                    if 'setType' in onclick:
                        # Get button text from child text nodes
                        # Strategy 1: Search for first non-empty text node in children
                        button_text = ''
                        for j in range(i + 1, min(i + 10, len(node_names))):  # Check next 10 nodes
                            if node_names[j] == '#text':
                                text_content = node_values[j].strip()
                                if text_content and len(text_content) > 0:
                                    button_text = text_content
                                    debug.log(f"[TICKET SEAT TYPE] Extracted text from node {j}: '{button_text}'")
                                    break
                            # Stop when encountering another element (DIV, BUTTON, etc.)
                            elif node_names[j] in ['DIV', 'BUTTON', 'INPUT', 'SPAN', 'A']:
                                break

                        # Strategy 2: Fallback - Extract from onclick attribute if text is empty
                        if not button_text and 'setType' in onclick:
                            import re
                            match = re.search(r"setType\('[^']*','([^']*)'\)", onclick)
                            if match:
                                button_text = match.group(1)
                                debug.log(f"[TICKET SEAT TYPE] Extracted text from onclick: '{button_text}'")

                        ticket_buttons.append({
                            'backend_node_id': backend_node_ids[i],
                            'class': button_class,
                            'onclick': onclick,
                            'disabled': button_disabled,
                            'text': button_text,
                            'index': i
                        })

                        debug.log(f"[TICKET SEAT TYPE] Found button #{len(ticket_buttons)}: text='{button_text}', disabled={button_disabled}")

        debug.log(f"[TICKET SEAT TYPE] Found {len(ticket_buttons)} ticket type button(s)")

        if len(ticket_buttons) == 0:
            debug.log("[TICKET SEAT TYPE] No ticket type buttons found")
            return False

        # Step 4: Filter disabled buttons, then apply keyword_exclude here so that
        # keyword matching and the first-button fallback below share one clean
        # candidate list -- an excluded seat type can never be auto-picked.
        #
        # Guard the empty text: is_row_match_keyword reports a match for empty
        # text, so a button whose label could not be extracted would otherwise
        # count as excluded and drop out of the first-button fallback too.
        enabled_buttons = []
        for btn in ticket_buttons:
            if btn['disabled']:
                continue
            button_text = btn['text']
            if button_text and util.reset_row_text_if_match_keyword_exclude(config_dict, button_text):
                debug.log(f"[TICKET SEAT TYPE] Excluded by keyword_exclude: {button_text}")
                continue
            enabled_buttons.append(btn)

        debug.log(f"[TICKET SEAT TYPE] Found {len(enabled_buttons)} enabled button(s)")

        if len(enabled_buttons) == 0:
            debug.log("[TICKET SEAT TYPE] All buttons are disabled or excluded")
            return False

        # Step 5: Match button using keyword logic
        matched_button = _match_seat_type_button(enabled_buttons, area_keyword_item)
        if matched_button is not None:
            debug.log(f"[TICKET SEAT TYPE] Matched: {matched_button['text']}")

        # If no keyword match, select first enabled button as fallback
        if matched_button is None:
            matched_button = enabled_buttons[0]
            debug.log(f"[TICKET SEAT TYPE] No keyword match, using first button: {matched_button['text']}")

        # Step 6: Click button using CDP
        try:
            # Initialize DOM
            await tab.send(cdp.dom.get_document())

            # Convert backend_node_id to node_id
            result = await tab.send(cdp.dom.push_nodes_by_backend_ids_to_frontend([matched_button['backend_node_id']]))
            node_id = result[0]

            debug.log(f"[TICKET SEAT TYPE] Button node_id: {node_id}")

            # Scroll element into view
            await tab.send(cdp.dom.scroll_into_view_if_needed(node_id=node_id))
            await tab.sleep(0.2)

            # Use CDP Runtime.callFunctionOn to click button
            from zendriver.cdp import runtime

            # Resolve node to RemoteObject
            resolved = await tab.send(cdp.dom.resolve_node(node_id=node_id))

            # Get object_id from resolved node
            if hasattr(resolved, 'object'):
                remote_object_id = resolved.object.object_id
            elif hasattr(resolved, 'object_id'):
                remote_object_id = resolved.object_id
            else:
                debug.log(f"[TICKET SEAT TYPE] Error: Could not find object_id in resolved node")
                return False

            debug.log(f"[TICKET SEAT TYPE] Resolved button object_id: {remote_object_id}")

            # Call click() on the remote object
            click_result = await tab.send(runtime.call_function_on(
                function_declaration='function() { this.click(); return true; }',
                object_id=remote_object_id,
                return_by_value=True
            ))

            debug.log(f"[TICKET SEAT TYPE] Button clicked, result: {click_result}")

            if click_result:
                is_seat_type_assigned = True
                debug.log(f"[TICKET SEAT TYPE] Successfully clicked: {matched_button['text']}")

                # Wait for seat table to load (initial wait for AJAX to start)
                await tab.sleep(1.5)

                # [Optimized] Smart wait using lightweight querySelector instead of DOM Snapshot
                seats_loaded = False
                for i in range(20):  # Max 10 seconds (20 * 0.5s)
                    try:
                        # Use querySelector - 10x faster than DOM Snapshot
                        check_result = await tab.evaluate('''
                            (() => {
                                const table = document.querySelector('#TBL');
                                // Check for TD with title attribute and cursor:pointer style
                                const seats = document.querySelectorAll('#TBL td[title][style*="cursor: pointer"]');
                                return {
                                    tableFound: !!table,
                                    seatCount: seats.length
                                };
                            })()
                        ''')

                        # Parse result using util function for nodriver CDP format
                        table_found = False
                        seat_count = 0
                        parsed_result = util.parse_nodriver_result(check_result)
                        if isinstance(parsed_result, dict):
                            table_found = parsed_result.get('tableFound', False)
                            seat_count = parsed_result.get('seatCount', 0)

                        # Success condition: table exists AND at least 1 seat found
                        if table_found and seat_count > 0:
                            seats_loaded = True
                            debug.log(f"[TICKET SEAT TYPE] Seats loaded: table found, {seat_count} available seats")
                            break
                        elif i == 19:
                            # Last attempt - show what's missing
                            debug.log(f"[TICKET SEAT TYPE] Warning: table_found={table_found}, seat_count={seat_count}")

                    except Exception as wait_exc:
                        if i == 19:
                            debug.log(f"[TICKET SEAT TYPE] querySelector error: {wait_exc}")

                    await tab.sleep(0.5)

                if not seats_loaded:
                    debug.log("[TICKET SEAT TYPE] Warning: Seats not fully loaded within 10 seconds")
            else:
                debug.log("[TICKET SEAT TYPE] Click failed")

        except Exception as click_exc:
            if debug.enabled:
                debug.log(f"[ERROR] CDP click error: {click_exc}")
                import traceback
                traceback.print_exc()

    except Exception as exc:
        debug.log(f"[ERROR] Ticket seat type selection error: {exc}")
        import traceback
        if debug.enabled:
            traceback.print_exc()

    debug.log(f"[TICKET SEAT TYPE] Assignment result: {is_seat_type_assigned}")

    return is_seat_type_assigned

async def _analyze_seat_quality(tab, config_dict):
    """
    偵測舞台方向並收集可用座位
    職責: 讀取舞台方向圖示、列出可選座位的 title（評分與排序由 _find_best_seats_in_row 負責）

    Returns: dict {'direction': 'up'|'down'|'left'|'right',
                   'availableSeats': 可用座位 title 列表,
                   'totalSeats': 可用座位數}；JS 結果非 dict 時回傳 {}
    """
    ticket_number = config_dict["ticket_number"]
    allow_non_adjacent = config_dict["advanced"]["disable_adjacent_seat"]
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)

    import json
    # 執行 JavaScript 分析座位品質
    result = await tab.evaluate(f'''
        (function() {{
            const ticketNumber = {ticket_number};
            const allowNonAdjacent = {json.dumps(allow_non_adjacent)};
            const showDebug = {json.dumps(show_debug)};
            const MIDDLE_AREA_MIN = 8;
            const MIDDLE_AREA_MAX = 18;

            // 偵測舞台方向
            const stageIcon = document.querySelector('#ctl00_ContentPlaceHolder1_lbStageArrow i');
            let stageDirection = 'up';

            if (showDebug) {{
                console.log('[TICKET SEAT] Stage icon element:', stageIcon ? 'found' : 'not found');
            }}

            if (stageIcon) {{
                if (stageIcon.classList.contains('fa-arrow-circle-up')) stageDirection = 'up';
                else if (stageIcon.classList.contains('fa-arrow-circle-down')) stageDirection = 'down';
                else if (stageIcon.classList.contains('fa-arrow-circle-left')) stageDirection = 'left';
                else if (stageIcon.classList.contains('fa-arrow-circle-right')) stageDirection = 'right';

                if (showDebug) {{
                    console.log('[TICKET SEAT] Detected stage direction:', stageDirection);
                }}
            }} else {{
                if (showDebug) {{
                    console.log('[TICKET SEAT] Stage icon not found, using default: up');
                }}
            }}

            // 【修復 1】取得所有可用座位 - 改用 JavaScript 過濾而不依賴 CSS 屬性選擇器
            const availableSeats = [];
            const allTableRows = document.querySelectorAll('table#TBL tbody tr, #locationChoice table tbody tr');

            Array.from(allTableRows).forEach(tr => {{
                const allTds = tr.children;
                for (let colIndex = 0; colIndex < allTds.length; colIndex++) {{
                    const seat = allTds[colIndex];
                    const style = seat.getAttribute('style');
                    const title = seat.getAttribute('title');

                    // 使用 JavaScript 檢查（更可靠）
                    if (style && title &&
                        style.includes('cursor: pointer') &&
                        style.includes('icon_chair_empty')) {{
                        availableSeats.push(seat);
                    }}
                }}
            }});

            if (showDebug) {{
                console.log('[TICKET SEAT] Stage: ' + stageDirection + ', Available: ' + availableSeats.length);
            }}

            return {{
                direction: stageDirection,
                availableSeats: availableSeats.map(s => s.getAttribute('title')),
                totalSeats: availableSeats.length
            }};
        }})();
    ''')

    # 轉換 CDP 格式 using util function
    result_dict = util.parse_nodriver_result(result) if not isinstance(result, dict) else result
    return result_dict if isinstance(result_dict, dict) else {}

async def _find_best_seats_in_row(tab, seat_analysis, config_dict):
    """
    在候選排/列中尋找最佳座位組合
    職責: 分組座位、分析品質、排優先度排序、搜尋最佳組合

    Args: seat_analysis 來自 _analyze_seat_quality 的結果
    Returns: dict 包含選定的座位集合
    """
    ticket_number = config_dict["ticket_number"]
    allow_non_adjacent = config_dict["advanced"]["disable_adjacent_seat"]
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)

    stage_direction = seat_analysis.get('direction', 'up')
    available_titles = seat_analysis.get('availableSeats', [])

    debug.log(f"[TICKET SEAT] Finding best seats: tickets={ticket_number}, "
          f"stage={stage_direction}, adjacent={not allow_non_adjacent}, "
          f"available={len(available_titles)}")

    import json
    # 執行 JavaScript 尋找最佳座位
    result = await tab.evaluate(f'''
        (function() {{
            const ticketNumber = {ticket_number};
            const allowNonAdjacent = {json.dumps(allow_non_adjacent)};
            const showDebug = {json.dumps(show_debug)};
            const stageDirection = {json.dumps(stage_direction)};
            const MIDDLE_AREA_MIN = 8;
            const MIDDLE_AREA_MAX = 18;

            if (showDebug) {{
                console.log('[TICKET SEAT] Starting seat selection algorithm...');
                console.log('[TICKET SEAT] DOM position tracking enabled for aisle detection');
            }}

            // 取得所有可用座位 - 使用與 _analyze_seat_quality 一致的選擇器
            const availableSeats = [];
            const allTableRowsCheck = document.querySelectorAll('table#TBL tbody tr, #locationChoice table tbody tr');
            Array.from(allTableRowsCheck).forEach(tr => {{
                const allTds = tr.children;
                for (let colIndex = 0; colIndex < allTds.length; colIndex++) {{
                    const seat = allTds[colIndex];
                    const style = seat.getAttribute('style');
                    const title = seat.getAttribute('title');
                    if (style && title && style.includes('cursor: pointer') && style.includes('icon_chair_empty')) {{
                        availableSeats.push(seat);
                    }}
                }}
            }});

            if (showDebug) {{
                console.log('[TICKET SEAT] Available seats found: ' + availableSeats.length);
            }}

            if (availableSeats.length < ticketNumber) {{
                return {{ success: false, found: availableSeats.length, selected: 0, reason: 'not_enough_seats' }};
            }}

            // 根據舞台方向分組及分析品質
            const selectedSeats = [];
            if (stageDirection === 'up' || stageDirection === 'down') {{
                // 按排分組（加入 DOM 位置追蹤）
                const rows = {{}};
                const allTableRows = document.querySelectorAll('table#TBL tbody tr, #locationChoice table tbody tr');

                Array.from(allTableRows).forEach((tr, rowIndexInTable) => {{
                    const allTds = tr.children;
                    for (let colIndex = 0; colIndex < allTds.length; colIndex++) {{
                        const seat = allTds[colIndex];
                        const style = seat.getAttribute('style');
                        const title = seat.getAttribute('title');

                        // 檢查是否為可選座位
                        if (style && title &&
                            style.includes('cursor: pointer') &&
                            style.includes('icon_chair_empty')) {{

                            if (title.includes('排') && title.includes('號')) {{
                                const parts = title.split('-');
                                if (parts.length >= 3) {{
                                    const rowNum = parseInt(parts[1].replace('排', ''));
                                    const seatNum = parseInt(parts[2].replace('號', ''));
                                    if (!rows[rowNum]) rows[rowNum] = [];

                                    // 【改進 1】記錄真實 DOM 位置
                                    rows[rowNum].push({{
                                        elem: seat,
                                        num: seatNum,
                                        title: title,
                                        domIndex: colIndex  // 新增：true 列位置用於走道偵測
                                    }});
                                }}
                            }}
                        }}
                    }}
                }});

                if (showDebug) {{
                    console.log('[TICKET SEAT] Rows grouped: ' + Object.keys(rows).length);
                }}

                // 分析品質並排序
                const rowQuality = [];
                for (const [rowNum, rowSeats] of Object.entries(rows)) {{
                    rowSeats.sort((a, b) => a.num - b.num);
                    const totalSeats = rowSeats.length;
                    const middleSeats = rowSeats.filter(s => s.num >= MIDDLE_AREA_MIN && s.num <= MIDDLE_AREA_MAX);
                    const middleCount = middleSeats.length;
                    const middleRatio = totalSeats > 0 ? middleCount / totalSeats : 0;

                    rowQuality.push({{
                        rowNum: parseInt(rowNum),
                        totalSeats: totalSeats,
                        middleCount: middleCount,
                        middleRatio: middleRatio,
                        seats: rowSeats,
                        middleSeats: middleSeats
                    }});
                }}

                // 三層優先度排序
                rowQuality.sort((a, b) => {{
                    const aHasEnough = a.middleCount >= ticketNumber;
                    const bHasEnough = b.middleCount >= ticketNumber;
                    if (aHasEnough && !bHasEnough) return -1;
                    if (!aHasEnough && bHasEnough) return 1;

                    if (Math.abs(a.middleRatio - b.middleRatio) > 0.1) {{
                        return b.middleRatio - a.middleRatio;
                    }}

                    if (stageDirection === 'up') {{
                        return a.rowNum - b.rowNum;
                    }} else {{
                        return b.rowNum - a.rowNum;
                    }}
                }});

                if (showDebug) {{
                    console.log('[TICKET SEAT] RowQuality count: ' + rowQuality.length);
                    if (rowQuality.length > 0) {{
                        console.log('[TICKET SEAT] First row: ' + rowQuality[0].rowNum +
                                   ', seats=' + rowQuality[0].totalSeats +
                                   ', middle=' + rowQuality[0].middleCount);
                    }}
                }}

                // 搜尋最佳座位組合
                for (const row of rowQuality) {{
                    let found = false;

                    if (!allowNonAdjacent) {{
                        // 【改進 2】先按 DOM 位置排序確保順序正確
                        row.middleSeats.sort((a, b) => a.domIndex - b.domIndex);
                        row.seats.sort((a, b) => a.domIndex - b.domIndex);

                        // 先找中間區域的連續座位
                        if (row.middleSeats.length >= ticketNumber) {{
                            for (let i = 0; i <= row.middleSeats.length - ticketNumber; i++) {{
                                let continuous = true;
                                for (let j = 0; j < ticketNumber - 1; j++) {{
                                    // 【改進 2】使用 DOM 位置差（domGap）判斷連續性
                                    const currentDomIdx = row.middleSeats[i+j].domIndex;
                                    const nextDomIdx = row.middleSeats[i+j+1].domIndex;
                                    const domGap = nextDomIdx - currentDomIdx;

                                    if (domGap > 1) {{
                                        // DOM 位置不連續（中間有走道或空格）
                                        continuous = false;
                                        if (showDebug) {{
                                            console.log('[TICKET SEAT] Aisle detected: ' +
                                                       row.middleSeats[i+j].title + ' to ' +
                                                       row.middleSeats[i+j+1].title +
                                                       ' (domGap=' + domGap + ')');
                                        }}
                                        break;
                                    }}
                                }}
                                if (continuous) {{
                                    for (let j = 0; j < ticketNumber; j++) {{
                                        selectedSeats.push(row.middleSeats[i+j]);
                                    }}
                                    found = true;
                                    if (showDebug) {{
                                        console.log('[TICKET SEAT] Selected ' + ticketNumber +
                                                   ' seats from middle area');
                                    }}
                                    break;
                                }}
                            }}
                        }}

                        // 回退到全排搜尋
                        if (!found) {{
                            for (let i = 0; i <= row.seats.length - ticketNumber; i++) {{
                                let continuous = true;
                                for (let j = 0; j < ticketNumber - 1; j++) {{
                                    // 【改進 2】使用 DOM 位置差判斷連續性
                                    const currentDomIdx = row.seats[i+j].domIndex;
                                    const nextDomIdx = row.seats[i+j+1].domIndex;
                                    const domGap = nextDomIdx - currentDomIdx;

                                    if (domGap > 1) {{
                                        continuous = false;
                                        if (showDebug && i === 0) {{
                                            console.log('[TICKET SEAT] Gap in full row: ' +
                                                       row.seats[i+j].title + ' (domGap=' + domGap + ')');
                                        }}
                                        break;
                                    }}
                                }}
                                if (continuous) {{
                                    for (let j = 0; j < ticketNumber; j++) {{
                                        selectedSeats.push(row.seats[i+j]);
                                    }}
                                    found = true;
                                    if (showDebug) {{
                                        console.log('[TICKET SEAT] Selected ' + ticketNumber +
                                                   ' seats from full row');
                                    }}
                                    break;
                                }}
                            }}
                        }}
                    }} else {{
                        // 不連續模式：從中間選起
                        if (row.middleSeats.length >= ticketNumber) {{
                            const startIdx = Math.floor((row.middleSeats.length - ticketNumber) / 2);
                            for (let i = 0; i < ticketNumber; i++) {{
                                selectedSeats.push(row.middleSeats[startIdx + i]);
                            }}
                            found = true;
                        }} else {{
                            const startIdx = Math.max(0, Math.floor((row.totalSeats - ticketNumber) / 2));
                            for (let i = 0; i < Math.min(ticketNumber, row.totalSeats); i++) {{
                                if (startIdx + i < row.seats.length) {{
                                    selectedSeats.push(row.seats[startIdx + i]);
                                }}
                            }}
                            found = true;
                        }}
                    }}

                    if (selectedSeats.length >= ticketNumber) break;
                }}
            }} else {{
                // 【改進 3】按列分組（舞台在左/右）- 加入 DOM 位置追蹤與品質分析
                const columns = {{}};
                const MIDDLE_ROW_MIN = 5;
                const MIDDLE_ROW_MAX = 15;

                // 遍歷表格，按列收集座位並記錄 DOM 垂直位置
                const allTableRows = document.querySelectorAll('table#TBL tbody tr, #locationChoice table tbody tr');
                Array.from(allTableRows).forEach((tr, rowIndexInTable) => {{
                    const allTds = tr.children;
                    for (let colIndex = 0; colIndex < allTds.length; colIndex++) {{
                        const seat = allTds[colIndex];
                        const style = seat.getAttribute('style');
                        const title = seat.getAttribute('title');

                        if (style && title &&
                            style.includes('cursor: pointer') &&
                            style.includes('icon_chair_empty')) {{

                            if (title.includes('排') && title.includes('號')) {{
                                const parts = title.split('-');
                                if (parts.length >= 3) {{
                                    const rowNum = parseInt(parts[1].replace('排', ''));
                                    const seatNum = parseInt(parts[2].replace('號', ''));
                                    if (!columns[seatNum]) columns[seatNum] = [];

                                    // 記錄垂直 DOM 位置（用於垂直連續性檢查）
                                    columns[seatNum].push({{
                                        elem: seat,
                                        rowNum: rowNum,
                                        title: title,
                                        domIndex: rowIndexInTable  // 垂直位置
                                    }});
                                }}
                            }}
                        }}
                    }}
                }});

                // 分析列品質（中間排優先）
                const columnQuality = [];
                for (const [seatNum, columnSeats] of Object.entries(columns)) {{
                    columnSeats.sort((a, b) => a.domIndex - b.domIndex);
                    const totalSeats = columnSeats.length;
                    const middleSeats = columnSeats.filter(s =>
                        s.rowNum >= MIDDLE_ROW_MIN && s.rowNum <= MIDDLE_ROW_MAX
                    );
                    const middleCount = middleSeats.length;
                    const middleRatio = totalSeats > 0 ? middleCount / totalSeats : 0;

                    columnQuality.push({{
                        seatNum: parseInt(seatNum),
                        totalSeats: totalSeats,
                        middleCount: middleCount,
                        middleRatio: middleRatio,
                        seats: columnSeats,
                        middleSeats: middleSeats
                    }});
                }}

                // 三層優先度排序
                columnQuality.sort((a, b) => {{
                    const aHasEnough = a.middleCount >= ticketNumber;
                    const bHasEnough = b.middleCount >= ticketNumber;
                    if (aHasEnough && !bHasEnough) return -1;
                    if (!aHasEnough && bHasEnough) return 1;

                    if (Math.abs(a.middleRatio - b.middleRatio) > 0.1) {{
                        return b.middleRatio - a.middleRatio;
                    }}

                    // 舞台方向排序
                    if (stageDirection === 'left') {{
                        return a.seatNum - b.seatNum;  // 左舞台：小號優先
                    }} else {{
                        return b.seatNum - a.seatNum;  // 右舞台：大號優先
                    }}
                }});

                if (showDebug) {{
                    console.log('[TICKET SEAT] Left/Right stage: ' + stageDirection +
                               ', columns found: ' + columnQuality.length);
                }}

                // 搜尋最佳座位組合（兩階段搜尋 + DOM 連續性檢查）
                for (const column of columnQuality) {{
                    let found = false;

                    if (!allowNonAdjacent) {{
                        // 先找中間排的連續座位
                        if (column.middleSeats.length >= ticketNumber) {{
                            for (let i = 0; i <= column.middleSeats.length - ticketNumber; i++) {{
                                let continuous = true;
                                for (let j = 0; j < ticketNumber - 1; j++) {{
                                    const domGap = column.middleSeats[i+j+1].domIndex -
                                                  column.middleSeats[i+j].domIndex;
                                    if (domGap > 1) {{
                                        continuous = false;
                                        break;
                                    }}
                                }}
                                if (continuous) {{
                                    for (let j = 0; j < ticketNumber; j++) {{
                                        selectedSeats.push(column.middleSeats[i+j]);
                                    }}
                                    found = true;
                                    if (showDebug) {{
                                        console.log('[TICKET SEAT] Selected from middle rows');
                                    }}
                                    break;
                                }}
                            }}
                        }}

                        // 回退到全列搜尋
                        if (!found) {{
                            for (let i = 0; i <= column.seats.length - ticketNumber; i++) {{
                                let continuous = true;
                                for (let j = 0; j < ticketNumber - 1; j++) {{
                                    const domGap = column.seats[i+j+1].domIndex -
                                                  column.seats[i+j].domIndex;
                                    if (domGap > 1) {{
                                        continuous = false;
                                        break;
                                    }}
                                }}
                                if (continuous) {{
                                    for (let j = 0; j < ticketNumber; j++) {{
                                        selectedSeats.push(column.seats[i+j]);
                                    }}
                                    found = true;
                                    if (showDebug) {{
                                        console.log('[TICKET SEAT] Selected from full column');
                                    }}
                                    break;
                                }}
                            }}
                        }}
                    }} else {{
                        // 不連續模式：從中間選起
                        if (column.middleSeats.length >= ticketNumber) {{
                            const startIdx = Math.floor((column.middleSeats.length - ticketNumber) / 2);
                            for (let i = 0; i < ticketNumber; i++) {{
                                selectedSeats.push(column.middleSeats[startIdx + i]);
                            }}
                            found = true;
                        }} else {{
                            const startIdx = Math.max(0, Math.floor((column.totalSeats - ticketNumber) / 2));
                            for (let i = 0; i < Math.min(ticketNumber, column.totalSeats); i++) {{
                                if (startIdx + i < column.seats.length) {{
                                    selectedSeats.push(column.seats[startIdx + i]);
                                }}
                            }}
                            found = true;
                        }}
                    }}

                    if (selectedSeats.length >= ticketNumber) break;
                }}
            }}

            // 【跨排選座】當允許不連續座位且仍未選到足夠座位時，從所有可用座位中選擇
            if (selectedSeats.length < ticketNumber && allowNonAdjacent && availableSeats.length >= ticketNumber) {{
                if (showDebug) {{
                    console.log('[TICKET SEAT] Cross-row selection: selecting from all available seats');
                }}
                selectedSeats.length = 0; // 清空之前的結果
                // 收集所有可用座位資訊
                const allSeatsWithInfo = [];
                const crossRowTableRows = document.querySelectorAll('table#TBL tbody tr, #locationChoice table tbody tr');
                Array.from(crossRowTableRows).forEach((tr, rowIdx) => {{
                    const allTds = tr.children;
                    for (let colIdx = 0; colIdx < allTds.length; colIdx++) {{
                        const seat = allTds[colIdx];
                        const style = seat.getAttribute('style');
                        const title = seat.getAttribute('title');
                        if (style && title && style.includes('cursor: pointer') && style.includes('icon_chair_empty')) {{
                            allSeatsWithInfo.push({{ title: title, rowIdx: rowIdx, colIdx: colIdx }});
                        }}
                    }}
                }});
                // 選擇前 ticketNumber 個座位
                for (let i = 0; i < Math.min(ticketNumber, allSeatsWithInfo.length); i++) {{
                    selectedSeats.push(allSeatsWithInfo[i]);
                }}
            }}

            if (showDebug) {{
                console.log('[TICKET SEAT] Algorithm result: found=' + availableSeats.length +
                           ', selected=' + selectedSeats.length);
                if (selectedSeats.length > 0) {{
                    console.log('[TICKET SEAT] Selected titles: ' +
                               selectedSeats.map(s => s.title).join(', '));
                }}
            }}

            return {{
                success: selectedSeats.length > 0,
                selectedSeats: selectedSeats.map(s => ({{ title: s.title }})),
                count: selectedSeats.length
            }};
        }})();
    ''')

    # 轉換 CDP 格式 using util function
    result_dict = util.parse_nodriver_result(result) if not isinstance(result, dict) else result

    debug.log(f"[TICKET SEAT] _find_best_seats result: {result_dict}")

    return result_dict if isinstance(result_dict, dict) else {}

async def _execute_seat_selection(tab, seats_to_click, config_dict):
    """
    執行座位點擊操作
    職責: 驗證座位、點擊座位、回報結果

    【修復 BUG-001】使用演算法選定的座位 title 列表而非簡單取前 N 個
    問題：原邏輯忽略 seats_to_click 參數，導致選到不連續座位
    解決：使用 selectedSeats 中的 title 列表精確定位並點擊

    Args: seats_to_click 來自 _find_best_seats_in_row 的座位集合
    Returns: bool 是否成功選擇座位
    """
    ticket_number = config_dict["ticket_number"]
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)

    # 【修復 BUG-001】提取演算法選定的座位 title 列表
    selected_seat_titles = []
    use_algorithm_result = False

    debug.log(f"[TICKET SEAT] _execute input: type={type(seats_to_click)}, value={seats_to_click}")

    if seats_to_click and isinstance(seats_to_click, dict):
        if 'selectedSeats' in seats_to_click and seats_to_click['selectedSeats']:
            selected_seat_titles = [s['title'] for s in seats_to_click['selectedSeats']]
            use_algorithm_result = len(selected_seat_titles) > 0

            debug.log(f"[TICKET SEAT] Using algorithm selected seats: {selected_seat_titles}")
        else:
            debug.log(f"[TICKET SEAT] No selectedSeats in result, keys={seats_to_click.keys()}")

    import json
    # 執行 JavaScript 點擊座位
    result = await tab.evaluate(f'''
        (function() {{
            const ticketNumber = {ticket_number};
            const showDebug = {json.dumps(show_debug)};
            const selectedTitles = {json.dumps(selected_seat_titles)};
            const useAlgorithm = {json.dumps(use_algorithm_result)};

            let clickedCount = 0;
            const clickedTitles = [];

            // 【修復 BUG-001】優先使用演算法選定的座位
            if (useAlgorithm && selectedTitles.length > 0) {{
                for (const targetTitle of selectedTitles) {{
                    // 使用與 _analyze_seat_quality 一致的選擇器
                    let seat = document.querySelector(
                        `table#TBL td[title="${{targetTitle}}"][style*="cursor: pointer"]`
                    );
                    if (!seat) {{
                        seat = document.querySelector(
                            `#locationChoice table td[title="${{targetTitle}}"][style*="cursor: pointer"]`
                        );
                    }}
                    if (seat && seat.getAttribute('style').includes('icon_chair_empty')) {{
                        seat.click();
                        clickedCount++;
                        clickedTitles.push(targetTitle);
                        if (showDebug) {{
                            console.log('[SUCCESS] Selected algorithm seat: ' + targetTitle);
                        }}
                    }}
                }}
            }} else {{
                // [FALLBACK] Algorithm failed - ensure only selecting consecutive seats
                if (showDebug) {{
                    console.log('[FALLBACK] Algorithm result empty, using fallback with direction-aware check');
                }}

                // Step 1: Detect stage direction
                const stageIcon = document.querySelector('#ctl00_ContentPlaceHolder1_lbStageArrow i');
                let stageDirection = 'up'; // default
                if (stageIcon) {{
                    if (stageIcon.classList.contains('fa-arrow-circle-up')) stageDirection = 'up';
                    else if (stageIcon.classList.contains('fa-arrow-circle-down')) stageDirection = 'down';
                    else if (stageIcon.classList.contains('fa-arrow-circle-left')) stageDirection = 'left';
                    else if (stageIcon.classList.contains('fa-arrow-circle-right')) stageDirection = 'right';
                }}
                if (showDebug) {{
                    console.log('[FALLBACK] Stage direction: ' + stageDirection);
                }}

                // 使用與 _analyze_seat_quality 一致的選擇器
                const availableSeats = [];
                const allTableRowsFallback = document.querySelectorAll('table#TBL tbody tr, #locationChoice table tbody tr');
                Array.from(allTableRowsFallback).forEach(tr => {{
                    const allTds = tr.children;
                    for (let colIndex = 0; colIndex < allTds.length; colIndex++) {{
                        const seat = allTds[colIndex];
                        const style = seat.getAttribute('style');
                        const title = seat.getAttribute('title');
                        if (style && title && style.includes('cursor: pointer') && style.includes('icon_chair_empty')) {{
                            availableSeats.push(seat);
                        }}
                    }}
                }});

                let foundSeats = [];

                if (stageDirection === 'up' || stageDirection === 'down') {{
                    // Stage at top/bottom: group by ROW, consecutive = same row
                    const rows = {{}};
                    availableSeats.forEach(seat => {{
                        const title = seat.getAttribute('title');
                        if (title && title.includes('-') && title.includes('排')) {{
                            const parts = title.split('-');
                            if (parts.length >= 2) {{
                                const rowNum = parseInt(parts[1].replace('排', ''));
                                if (!rows[rowNum]) rows[rowNum] = [];
                                const parent = seat.parentElement;
                                const colIdx = parent ? Array.from(parent.children).indexOf(seat) : 0;
                                rows[rowNum].push({{ elem: seat, title: title, colIdx: colIdx }});
                            }}
                        }}
                    }});

                    // Sort rows: up=smaller first, down=larger first
                    const sortedRowNums = Object.keys(rows).sort((a, b) => {{
                        return stageDirection === 'up' ? parseInt(a) - parseInt(b) : parseInt(b) - parseInt(a);
                    }});

                    for (const rowNum of sortedRowNums) {{
                        const rowSeats = rows[rowNum];
                        rowSeats.sort((a, b) => a.colIdx - b.colIdx);

                        for (let i = 0; i <= rowSeats.length - ticketNumber; i++) {{
                            let continuous = true;
                            for (let j = 0; j < ticketNumber - 1; j++) {{
                                if (rowSeats[i + j + 1].colIdx - rowSeats[i + j].colIdx > 1) {{
                                    continuous = false;
                                    break;
                                }}
                            }}
                            if (continuous) {{
                                foundSeats = rowSeats.slice(i, i + ticketNumber);
                                break;
                            }}
                        }}
                        if (foundSeats.length >= ticketNumber) break;
                    }}
                }} else {{
                    // Stage at left/right: group by SEAT NUMBER (column), consecutive = same column
                    const columns = {{}};
                    availableSeats.forEach(seat => {{
                        const title = seat.getAttribute('title');
                        if (title && title.includes('-') && title.includes('號')) {{
                            const parts = title.split('-');
                            if (parts.length >= 3) {{
                                const seatNum = parseInt(parts[2].replace('號', ''));
                                const rowNum = parseInt(parts[1].replace('排', ''));
                                if (!columns[seatNum]) columns[seatNum] = [];
                                const parent = seat.parentElement;
                                const rowIdx = parent && parent.parentElement ?
                                    Array.from(parent.parentElement.children).indexOf(parent) : 0;
                                columns[seatNum].push({{ elem: seat, title: title, rowIdx: rowIdx, rowNum: rowNum }});
                            }}
                        }}
                    }});

                    // Sort columns: left=smaller first, right=larger first
                    const sortedColNums = Object.keys(columns).sort((a, b) => {{
                        return stageDirection === 'left' ? parseInt(a) - parseInt(b) : parseInt(b) - parseInt(a);
                    }});

                    for (const colNum of sortedColNums) {{
                        const colSeats = columns[colNum];
                        colSeats.sort((a, b) => a.rowIdx - b.rowIdx);

                        for (let i = 0; i <= colSeats.length - ticketNumber; i++) {{
                            let continuous = true;
                            for (let j = 0; j < ticketNumber - 1; j++) {{
                                if (colSeats[i + j + 1].rowIdx - colSeats[i + j].rowIdx > 1) {{
                                    continuous = false;
                                    break;
                                }}
                            }}
                            if (continuous) {{
                                foundSeats = colSeats.slice(i, i + ticketNumber);
                                break;
                            }}
                        }}
                        if (foundSeats.length >= ticketNumber) break;
                    }}
                }}

                // Click the found seats
                for (const seatObj of foundSeats) {{
                    seatObj.elem.click();
                    clickedCount++;
                    clickedTitles.push(seatObj.title);
                    if (showDebug) {{
                        console.log('[FALLBACK] Selected seat: ' + seatObj.title);
                    }}
                }}
            }}

            if (showDebug) {{
                console.log('[TICKET SEAT] Clicked ' + clickedCount + '/' + ticketNumber + ' seats');
            }}

            return {{
                success: clickedCount > 0,
                clicked: clickedCount,
                titles: clickedTitles
            }};
        }})();
    ''')

    # 轉換 CDP 格式 using util function
    result_dict = util.parse_nodriver_result(result) if not isinstance(result, dict) else result
    if not isinstance(result_dict, dict):
        result_dict = {}
    return result_dict.get('success', False)

async def nodriver_ticket_seat_auto_select(tab, config_dict):
    """
    年代售票 - 自動選擇座位，優化策略：中間區域優先 + 舞台方向智慧選座

    [TESTED] 已完整測試 - T005 函數重構驗證
    [TESTED] 已完整測試 - 舞台方向感知選座 (T007)
    [TESTED] 已完整測試 - 中間區域優先策略

    Reference: docs/02-development/ticket_seat_selection_algorithm.md

    [T005 重構] 分解為 3 個子函數協調器
    - _analyze_seat_quality(): 偵測舞台方向、收集可用座位
    - _find_best_seats_in_row(): 尋找最佳座位
    - _execute_seat_selection(): 執行座位點擊
    """
    # 函數開始檢查暫停 [T004修正]
    if await check_and_handle_pause(config_dict):
        return False

    is_seat_assigned = False
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)

    try:
        # Step 1: 分析座位品質
        seat_analysis = await _analyze_seat_quality(tab, config_dict)

        debug.log(f"[TICKET SEAT] Stage direction: {seat_analysis.get('direction', 'unknown')}")
        debug.log(f"[TICKET SEAT] Found {seat_analysis.get('totalSeats', 0)} available seats")

        # Step 2: 尋找最佳座位組合
        best_seats = await _find_best_seats_in_row(tab, seat_analysis, config_dict)

        # Step 3: 執行座位選擇
        is_seat_assigned = await _execute_seat_selection(tab, best_seats, config_dict)

        if is_seat_assigned:
            debug.log(f"[TICKET SEAT] Selected {best_seats.get('count', 0)} seats successfully")

    except Exception as exc:
        debug.log(f"[ERROR] Seat selection error: {exc}")
        import traceback
        if debug.enabled:
            traceback.print_exc()

    return is_seat_assigned

async def _ticket_captcha_image(tab):
    """The src of the captcha image, None when the page cannot be read."""
    state = await _kham_order_page_state(tab)
    return state["image"] if state else None


async def _ticket_is_order_accepted(tab, config_dict, captcha_image):
    """Stage 11: read the reply to an add-to-cart; False when the site refused it.

    No dialog counts as accepted, as on kham: the reply may be a redirect.
    captcha_image is the image src from before the order.
    """
    if config_dict["ocr_captcha"]["enable"]:
        if await _handle_post_submit_dialog(tab, config_dict) == "error":
            # The page's own script never swaps the image. Left as it is, the
            # next pass would read the same text and order it again.
            if captcha_image is not None and await _ticket_captcha_image(tab) == captcha_image:
                await nodriver_kham_refresh_captcha(tab, config_dict)
            return False
    else:
        # The captcha text is the user's, maybe half typed: close the dialog only.
        await tab.sleep(0.5)
        await nodriver_ticket_close_dialog_with_retry(tab, config_dict, max_attempts=10, interval=0.5)
    if config_dict["advanced"]["play_sound"]["order"]:
        play_sound_while_ordering(config_dict)
    return True


async def nodriver_ticket_seat_main(tab, config_dict, ocr, domain_name):
    """
    年代售票座位選擇主流程：票別選擇 -> 座位選擇 -> 驗證碼 -> 提交

    [TESTED] 已完整測試 - 主流程協調驗證
    [TESTED] 已完整測試 - 票別->座位->驗證碼->提交

    """
    # 函數開始檢查暫停 [T004修正]
    if await check_and_handle_pause(config_dict):
        return False, False, False

    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)
    ticket_number = config_dict["ticket_number"]

    # Step 0: Check if seats are already selected (avoid duplicate selection)
    already_selected_count = 0
    try:
        check_result = await tab.evaluate('''
            (() => {
                const selectedSeats = document.querySelectorAll('#TBL td[style*="icon_chair_select"]');
                return selectedSeats.length;
            })()
        ''')
        if isinstance(check_result, int):
            already_selected_count = check_result
        elif isinstance(check_result, dict):
            already_selected_count = check_result.get('value', 0)

        debug.log(f"[TICKET SEAT] Already selected seats: {already_selected_count}")
    except Exception as exc:
        debug.log(f"[TICKET SEAT] Error checking selected seats: {exc}")

    # If already selected enough seats, skip seat selection and go to submit
    if already_selected_count >= ticket_number:
        debug.log(f"[TICKET SEAT] Already have {already_selected_count} seats (need {ticket_number}), skipping to submit")
        is_seat_type_assigned = True
        is_seat_assigned = True
    else:
        # Step 1: Select seat type
        area_keyword = config_dict["area_auto_select"]["area_keyword"].strip()
        is_seat_type_assigned = await nodriver_ticket_seat_type_auto_select(
            tab, config_dict, area_keyword
        )

        # Step 2: Select seats
        is_seat_assigned = False
        if is_seat_type_assigned:
            # Additional wait for DOM to fully stabilize after AJAX update
            # Increased to 2s to ensure AJAX completes
            await tab.sleep(2.0)
            is_seat_assigned = await nodriver_ticket_seat_auto_select(tab, config_dict)

    # Step 3: Handle captcha (reuse KHAM OCR)
    is_captcha_sent = False
    if is_seat_assigned and config_dict["ocr_captcha"]["enable"]:
        try:
            # Find captcha input field
            captcha_input = await tab.query_selector('#ctl00_ContentPlaceHolder1_CHK')
            if captcha_input:
                # Reuse KHAM's OCR handling function
                model_name = "UTK0205"
                is_captcha_sent = await nodriver_kham_captcha(
                    tab, config_dict, ocr, model_name
                )
        except Exception as exc:
            debug.log(f"[ERROR] Captcha processing error: {exc}")

    # Step 4: Submit order
    is_submit_success = False
    if is_seat_assigned and (not config_dict["ocr_captcha"]["enable"] or is_captcha_sent):
        if await _kham_leave_submit_to_user(tab, config_dict):
            return False
        try:
            captcha_image = await _ticket_captcha_image(tab)
            # 【修復 2】使用純 JavaScript 實作以避免 Element 序列化問題，加入多個備用選擇器
            import json
            result = await tab.evaluate(f'''
                (function() {{
                    const showDebug = {json.dumps(show_debug)};

                    // [Optimized] Simplified selector - MCP test confirmed .sumitButton is sufficient
                    const submitButton = document.querySelector('button.sumitButton');

                    if (showDebug) {{
                        console.log('[TICKET SUBMIT] Button found:', !!submitButton);
                        if (submitButton) {{
                            console.log('[TICKET SUBMIT] Button classes:', submitButton.className);
                            console.log('[TICKET SUBMIT] Button text:', submitButton.textContent);
                            console.log('[TICKET SUBMIT] Button disabled:', submitButton.disabled);
                        }}
                    }}

                    if (submitButton && !submitButton.disabled) {{
                        if (showDebug) {{
                            console.log('[TICKET SUBMIT] Clicking submit button...');
                        }}
                        submitButton.click();
                        return true;
                    }}

                    if (showDebug) {{
                        console.log('[TICKET SUBMIT] Submit button not available');
                    }}
                    return false;
                }})();
            ''')

            # 轉換 CDP 格式 (布林值)
            if isinstance(result, list) and len(result) == 2:
                # CDP format: ['value', {'type': 'boolean', 'value': True/False}]
                is_submit_success = result[1].get('value', False) if isinstance(result[1], dict) else result
            else:
                is_submit_success = result

            if is_submit_success:
                debug.log("[TICKET SUBMIT] Order button clicked")

                is_submit_success = await _ticket_is_order_accepted(tab, config_dict, captcha_image)

        except Exception as exc:
            debug.log(f"[ERROR] Submit exception: {exc}")
            # Fallback: use JavaScript to force submit (same as Chrome)
            try:
                await tab.evaluate('addShoppingCart1();')
                is_submit_success = True
                if config_dict["advanced"]["play_sound"]["order"]:
                    play_sound_while_ordering(config_dict)
                debug.log("[TICKET SUBMIT] Submitted via fallback method")
            except Exception as exc2:
                debug.log(f"[ERROR] Fallback submit error: {exc2}")

    # Step 5: Check for seat taken dialog and retry if needed
    if not is_submit_success:
        is_seat_taken = await nodriver_ticket_check_seat_taken_dialog(tab, config_dict)
        if is_seat_taken:
            # Seat was taken, retry seat selection
            await tab.sleep(0.5)
            is_seat_assigned = await nodriver_ticket_seat_auto_select(tab, config_dict)

            # Retry captcha if needed
            if is_seat_assigned and config_dict["ocr_captcha"]["enable"]:
                try:
                    captcha_input = await tab.query_selector('#ctl00_ContentPlaceHolder1_CHK')
                    if captcha_input:
                        model_name = "UTK0205"
                        is_captcha_sent = await nodriver_kham_captcha(
                            tab, config_dict, ocr, model_name
                        )
                except Exception as exc:
                    debug.log(f"[ERROR] Retry captcha error: {exc}")

            # Retry submit
            if (is_seat_assigned and (not config_dict["ocr_captcha"]["enable"] or is_captcha_sent)
                    and not await _kham_leave_submit_to_user(tab, config_dict)):
                try:
                    captcha_image = await _ticket_captcha_image(tab)
                    result = await tab.evaluate('''
                        (function() {
                            const button = document.querySelector('button.sumitButton[onclick*="addShoppingCart1"]');
                            if (button && !button.disabled) {
                                button.click();
                                return true;
                            }
                            return false;
                        })();
                    ''')

                    if isinstance(result, list) and len(result) == 2:
                        is_submit_success = result[1].get('value', False) if isinstance(result[1], dict) else result
                    else:
                        is_submit_success = result

                    if is_submit_success:
                        debug.log("[TICKET SUBMIT] Order button clicked after retry")

                        is_submit_success = await _ticket_is_order_accepted(tab, config_dict, captcha_image)

                except Exception as exc:
                    debug.log(f"[ERROR] Retry submit error: {exc}")

    debug.log(f"[TICKET SEAT MAIN] Type:{is_seat_type_assigned} "
          f"Seat:{is_seat_assigned} Submit:{is_submit_success}")

    return is_submit_success

async def nodriver_ticket_check_seat_taken_dialog(tab, config_dict):
    """
    檢查並處理「座位已被訂走」對話框
    對話框內容：「有部分座位已被訂走, 請再重新選取座位 !」

    [TESTED] 已完整測試 - 座位已被訂走對話框處理
    """
    # 函數開始檢查暫停 [T004修正]
    if await check_and_handle_pause(config_dict):
        return False

    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)
    is_dialog_found = False

    try:
        # 使用純 JavaScript 偵測對話框並點擊 OK 按鈕
        result = await tab.evaluate('''
            (function() {
                const dialog = document.querySelector('#dialog-message');
                if (!dialog) return false;

                const text = dialog.textContent || '';
                if (text.includes('座位已被訂走') || text.includes('請再重新選取座位')) {
                    // 找到 OK 按鈕並點擊
                    const okButton = document.querySelector('.ui-dialog-buttonset button[type="button"]');
                    if (okButton) {
                        okButton.click();
                        console.log('[TICKET DIALOG] Seat taken dialog closed');
                        return true;
                    }
                }
                return false;
            })();
        ''')

        # 轉換 CDP 格式
        if isinstance(result, list) and len(result) == 2:
            is_dialog_found = result[1].get('value', False) if isinstance(result[1], dict) else result
        else:
            is_dialog_found = result

        if is_dialog_found:
            debug.log("[TICKET DIALOG] Seat taken dialog detected and closed, will retry seat selection")

    except Exception as exc:
        debug.log(f"[ERROR] Dialog check error: {exc}")

    return is_dialog_found

async def nodriver_ticket_close_dialog_with_retry(tab, config_dict, max_attempts=5, interval=0.3):
    """
    [ticket.com.tw] 多次檢查並關閉對話框

    解決問題：網頁操作太快，對話框出現速度慢，單次檢查會錯過

    Args:
        tab: NoDriver tab
        config_dict: 設定字典
        max_attempts: 最大嘗試次數 (預設 5 次)
        interval: 每次嘗試間隔秒數 (預設 0.3 秒)

    Returns:
        bool: 是否成功關閉對話框
    """
    show_debug = config_dict["advanced"].get("verbose", False)
    debug = util.create_debug_logger(enabled=show_debug)
    dialog_closed = False

    for attempt in range(max_attempts):
        try:
            # 嘗試多種選擇器
            dialog_btn = await tab.query_selector('div.ui-dialog-buttonset > button.ui-button')
            if not dialog_btn:
                dialog_btn = await tab.query_selector('div.ui-dialog-buttonset > button[type="button"]')
            if not dialog_btn:
                dialog_btn = await tab.query_selector('.ui-dialog-buttonset button')

            if dialog_btn:
                await dialog_btn.click()
                dialog_closed = True
                debug.log(f"[TICKET DIALOG] Closed on attempt {attempt + 1}/{max_attempts}")
                # 等待一下讓對話框關閉動畫完成
                await tab.sleep(0.2)
                break
        except Exception as e:
            if attempt == max_attempts - 1:
                debug.log(f"[TICKET DIALOG] Close failed after {max_attempts} attempts: {e}")

        # 等待後再嘗試
        if attempt < max_attempts - 1:
            await tab.sleep(interval)

    return dialog_closed

async def nodriver_ticket_allow_not_adjacent_seat(tab, config_dict):
    """
    允許非連續座位

    [TESTED] 已完整測試 - 非連續座位許可

    Similar to: nodriver_check_checkbox_enhanced in nodriver_common.py
    """
    # 函數開始檢查暫停 [T004修正]
    if await check_and_handle_pause(config_dict):
        return False

    debug = util.create_debug_logger(config_dict)

    # Use JavaScript to directly check (NoDriver recommended approach)
    is_checked = await tab.evaluate('''
        (function() {
            const checkbox = document.querySelector('div.panel > span > input[type="checkbox"]');
            if (!checkbox) return false;

            // If already checked, return true
            if (checkbox.checked) return true;

            // Try to click
            try {
                checkbox.click();
                return checkbox.checked;
            } catch(e) {
                // Fallback: directly set checked property
                checkbox.checked = true;
                return checkbox.checked;
            }
        })();
    ''')

    debug.log(f"[ALLOW NOT ADJACENT] Checkbox checked: {is_checked}")

    return is_checked

async def nodriver_ticket_switch_to_auto_seat(tab):
    """
    切換到自動選座模式
    """
    is_switch_to_auto_seat = False

    try:
        # Find switch button (input with value BUY_TYPE_2)
        btn = await tab.query_selector('input[value="BUY_TYPE_2"]')

        if btn:
            # Check if already selected
            # Element.apply, not tab.evaluate(script, element): Tab.evaluate's
            # second positional argument is await_promise, not a script argument.
            is_checked = await btn.apply('(elem) => elem.checked === true')

            if not is_checked:
                # Not selected, click it
                try:
                    await btn.click()
                    is_switch_to_auto_seat = True
                except Exception:
                    # Fallback: use JavaScript to force click
                    try:
                        await btn.apply('(elem) => elem.click()')
                        is_switch_to_auto_seat = True
                    except:
                        pass
            else:
                # Already selected
                is_switch_to_auto_seat = True

    except Exception:
        pass

    return is_switch_to_auto_seat

