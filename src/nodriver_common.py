#!/usr/bin/env python3
#encoding=utf-8
"""
nodriver_common.py -- Shared DOM tools, pause mechanism, browser init, Cloudflare handling.

This module is the common foundation for all platform modules.
No platform-specific logic should be placed here.

Dependency: util.py, settings.py, chrome_downloader.py (no platform imports)
"""
import asyncio
import json
import math
import os
import sys
import time
import traceback
import urllib.parse

import zendriver.core.tab as zendriver_tab
from zendriver import cdp
from zendriver.core import element as zendriver_element
from zendriver.core import util as zendriver_util
from zendriver.core.config import Config, Screen

import util
import settings
import chrome_downloader

try:
    import ocr_engine
except Exception:
    pass


# ===== Constants =====

CONST_APP_VERSION = "TicketsHunter (2026.12.28)"

CONST_MAXBOT_ANSWER_ONLINE_FILE = "MAXBOT_ONLINE_ANSWER.txt"
CONST_MAXBOT_CONFIG_FILE = "settings.json"
CONST_MAXBOT_INT28_FILE = "MAXBOT_INT28_IDLE.txt"
CONST_MAXBOT_INT28_QUIT_FILE = "MAXBOT_INT28_QUIT.txt"
CONST_MAXBOT_LAST_URL_FILE = "MAXBOT_LAST_URL.txt"
CONST_MAXBOT_QUESTION_FILE = "MAXBOT_QUESTION.txt"

CONST_FROM_TOP_TO_BOTTOM = "from top to bottom"
CONST_FROM_BOTTOM_TO_TOP = "from bottom to top"
CONST_CENTER = "center"
CONST_RANDOM = "random"
CONST_OCR_CAPTCH_IMAGE_SOURCE_NON_BROWSER = "NonBrowser"
CONST_OCR_CAPTCH_IMAGE_SOURCE_CANVAS = "canvas"

CONST_WEBDRIVER_TYPE_NODRIVER = "nodriver"
CONST_CHROME_FAMILY = ["chrome","edge","brave"]
CONST_BROWSER_CONNECT_MAX_TRIES = 60
CONST_RELOAD_WAIT_POLL_SEC = 0.2
# Tries per CSS query when the match itself was added or replaced mid-query.
CONST_QUERY_MAX_TRIES = 3
# Headless Chrome reports an 800x600 screen by default, a known headless tell.
# The 48px bottom inset is the Windows task bar. zendriver applies it in headless
# mode only (Screen, 0.20.1); Chrome before 142 ignores it and stays at 800x600.
CONST_HEADLESS_SCREEN = Screen(1920, 1080, work_area_insets=(0, 0, 48, 0))
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"

# ===== Cloudflare bypass settings =====
# "auto"   - auto silent mode (recommended for daily use)
# "debug"  - verbose processing output, for debugging
# No other value is implemented; anything else behaves like "auto".
CLOUDFLARE_BYPASS_MODE = "auto"
CLOUDFLARE_MAX_RETRY = 3         # max retry count
CLOUDFLARE_WAIT_TIME = 3         # wait time after each attempt (seconds)
CLOUDFLARE_ENABLE_EXPERT_MODE = False  # True enables more aggressive browser args

# Horizontal position of the Turnstile checkbox within its iframe, as a
# fraction of the widget width, vertically centered. Measured from the iframe
# box model, never from the .cf-turnstile element -- that container can be the
# full width of the surrounding form. A ratio rather than a fixed pixel offset
# keeps the click on the box if Cloudflare ever ships a different widget size;
# this is the value zendriver's own verify_cf uses.
CONST_TURNSTILE_CHECKBOX_X_RATIO = 0.15

# Waiting for the token an embedded Turnstile writes into the page after a
# successful click. Cloudflare usually answers within 0.5-3s; 6s covers a slow
# round while still leaving room for the outer retry loop. The interval is the
# upper bound on how long a solved challenge goes unnoticed, which matters
# during an on-sale, so it stays well under half a second.
CLOUDFLARE_TOKEN_WAIT = 6
CLOUDFLARE_TOKEN_POLL = 0.25

# Shortest string accepted as a real Turnstile token. Unsolved widgets hold an
# empty value and a real token runs to hundreds of characters, so anything in
# between is a leftover rather than a pass.
CONST_TURNSTILE_MIN_TOKEN_LENGTH = 20


# ===== OCR Factory =====

def create_universal_ocr(config_dict):
    """Create OCR instance using the universal captcha model based on settings.

    Reads use_universal and path from config_dict["ocr_captcha"].
    Returns a CaptchaOcr with the universal model, or None if disabled or files not found.
    """
    use_universal = config_dict.get("ocr_captcha", {}).get("use_universal", True)
    if not use_universal:
        return None

    ocr_path = config_dict.get("ocr_captcha", {}).get("path", "")
    if not ocr_path:
        return None

    if not os.path.isabs(ocr_path):
        ocr_path = os.path.join(util.get_app_root(), ocr_path)

    onnx_path = os.path.join(ocr_path, "custom.onnx")
    charsets_path = os.path.join(ocr_path, "charsets.json")
    if not (os.path.exists(onnx_path) and os.path.exists(charsets_path)):
        debug = util.create_debug_logger(config_dict)
        debug.log(f"[OCR] Universal model files not found at: {ocr_path}")
        return None

    try:
        return ocr_engine.CaptchaOcr(
            import_onnx_path=onnx_path,
            charsets_path=charsets_path
        )
    except Exception as exc:
        debug = util.create_debug_logger(config_dict)
        debug.log(f"[OCR] Failed to load universal model: {exc}")
        return None


def warm_up_ocr(ocr):
    """Read one blank PNG so the first real captcha is not the slow one.

    Pillow loads its image plugins on the first open (about 35 ms), and the
    first run of a model is slower than the next ones.
    """
    from io import BytesIO
    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (120, 100), "white").save(buffer, format="PNG")
    ocr.classification(buffer.getvalue())


CONST_TIXCRAFT_TM_MODEL_PATH = "assets/model/tixcraft_tm"
CONST_DEFAULT_UNIVERSAL_PATH = "assets/model/universal"


def create_ocr_for_platform(config_dict):
    """Create the best OCR instance for the current platform.

    Priority:
    1. use_universal=False -> None (builtin model fallback in caller)
    2. User custom path (not the default) -> use user's path
    3. tixcraft / ticketmaster / indievox homepage -> try tixcraft_tm model
    4. Everything else -> universal model
    """
    ocr_cfg = config_dict.get("ocr_captcha", {})
    if not ocr_cfg.get("use_universal", True):
        return None

    user_path = ocr_cfg.get("path", "")

    # If user explicitly set a non-default path, respect it
    if user_path and user_path != CONST_DEFAULT_UNIVERSAL_PATH:
        return create_universal_ocr(config_dict)

    # Auto-select based on homepage
    homepage = config_dict.get("homepage", "")
    if util.is_site_url(homepage, "tixcraft.com", "indievox.com") or util.is_ticketmaster_url(homepage):
        override = dict(config_dict)
        override["ocr_captcha"] = dict(ocr_cfg)
        override["ocr_captcha"]["path"] = CONST_TIXCRAFT_TM_MODEL_PATH
        ocr = create_universal_ocr(override)
        if ocr is not None:
            debug = util.create_debug_logger(config_dict)
            debug.log(f"[OCR] Auto-selected tixcraft_tm model for {homepage}")
            return ocr

    return create_universal_ocr(config_dict)


# ===== Config Loading =====

def get_config_dict(args):
    app_root = util.get_app_root()
    config_filepath = os.path.join(app_root, CONST_MAXBOT_CONFIG_FILE)

    if args.input and len(args.input) > 0:
        config_filepath = args.input

    config_dict = None
    if os.path.isfile(config_filepath):
        try:
            with open(config_filepath, encoding='utf-8') as json_data:
                config_dict = json.load(json_data)
                config_dict = settings.migrate_config(config_dict)
        except Exception as e:
            print(f"[ERROR] Failed to load settings: {config_filepath}")
            print(f"[ERROR] {e}")
            config_dict = None

        if config_dict is not None:
            # Define a dictionary to map argument names to their paths in the config_dict
            arg_to_path = {
                "headless": ["advanced", "headless"],
                "homepage": ["homepage"],
                "ticket_number": ["ticket_number"],
                "browser": ["browser"],
                "proxy_server": ["advanced", "proxy_server_port"],
                "window_size": ["advanced", "window_size"],
                "date_auto_select_mode": ["date_auto_select", "mode"],
                "date_keyword": ["date_auto_select", "date_keyword"],
                "area_auto_select_mode": ["area_auto_select", "mode"],
                "area_keyword": ["area_auto_select", "area_keyword"]
            }

            # Update the config_dict based on the arguments
            for arg, path in arg_to_path.items():
                value = getattr(args, arg)
                if value and len(str(value)) > 0:
                    if arg in ("date_keyword", "area_keyword"):
                        value = util.format_keyword_for_config(value)
                    d = config_dict
                    for key in path[:-1]:
                        d = d[key]
                    d[path[-1]] = value

            # special case for headless to enable away from keyboard mode.
            is_headless_enable_ocr = False
            if config_dict["advanced"]["headless"]:
                # for tixcraft headless.
                if len(config_dict["accounts"]["tixcraft_sid"]) > 1:
                    is_headless_enable_ocr = True

            if is_headless_enable_ocr:
                config_dict["ocr_captcha"]["enable"] = True
                config_dict["ocr_captcha"]["force_submit"] = True

    return config_dict


def get_card_prefix(config_dict, required_length):
    """Return the configured card prefix cut to the length a platform asks for.

    contact.credit_card_prefix is read by ibon and TicketPlus, and the
    settings page takes 6 to 8 digits, so every reader states the length it
    needs (0 when the page does not say). Returns "" when the value is not all
    ASCII digits or is shorter than asked: a wrong prefix spends the
    submission, an empty one leaves the box for the user.
    """
    prefix = config_dict.get("contact", {}).get("credit_card_prefix", "").strip()
    if not (prefix.isascii() and prefix.isdigit()) or len(prefix) < required_length:
        return ""
    return prefix[:required_length] if required_length else prefix


# ===== Keyword Matching =====

def find_row_by_keyword(keyword_string, row_texts, debug, tag):
    """Return the index of the first row matching the highest-priority keyword.

    keyword_string is the stored form ('"a b","c"'): entries are tried in order
    and the words of one entry must all appear in the row, in any position.
    A nested list, which only a hand-edited settings.json can hold, is an AND
    of its items. Returns None when nothing matches or the string is not valid.
    """
    keywords = util.parse_keyword_string_to_array(keyword_string)
    debug.log(f"{tag} Start checking keywords in order: {keywords}")
    debug.log(f"{tag} Checking against {len(row_texts)} available rows...")

    for order, keyword in enumerate(keywords, start=1):
        parts = keyword if isinstance(keyword, list) else [keyword]
        words = [word for part in parts for word in str(part).split()]
        for index, row_text in enumerate(row_texts):
            if all(word in row_text for word in words):
                debug.log(f"{tag} Keyword #{order} matched: '{keyword}'")
                debug.log(f"{tag} Selected row: {' '.join(row_text.split())[:80]}")
                return index

    debug.log(f"{tag} All keywords failed to match")
    return None


# ===== File Utilities =====

def write_question_to_file(question_text):
    # Per-instance path: default instance keeps legacy root location.
    target_path = util.get_instance_state_path(CONST_MAXBOT_QUESTION_FILE)
    util.write_string_to_file(target_path, question_text)

def write_last_url_to_file(url):
    # Per-instance path: default instance keeps legacy root location.
    target_path = util.get_instance_state_path(CONST_MAXBOT_LAST_URL_FILE)
    util.write_string_to_file(target_path, url)


# ===== Notification =====

def play_sound_while_ordering(config_dict):
    app_root = util.get_app_root()
    captcha_sound_filename = os.path.join(app_root, config_dict["advanced"]["play_sound"]["filename"].strip())
    util.play_mp3_async(captcha_sound_filename)

def send_discord_notification(config_dict, stage, platform_name):
    """Send Discord webhook notification if configured.

    Args:
        config_dict: Configuration dictionary
        stage: "ticket" or "order"
        platform_name: Platform name (e.g., "TixCraft", "iBon")
    """
    adv = config_dict.get("advanced", {})
    webhook_url = adv.get("discord_webhook_url", "")
    if webhook_url:
        verbose = adv.get("verbose", False)
        custom_message = adv.get("discord_message", "")
        util.send_discord_webhook_async(
            webhook_url, stage, platform_name,
            verbose=verbose, custom_message=custom_message
        )

def send_telegram_notification(config_dict, stage, platform_name):
    """Send Telegram bot notification if configured.

    Args:
        config_dict: Configuration dictionary
        stage: "ticket" or "order"
        platform_name: Platform name (e.g., "TixCraft", "iBon")
    """
    adv = config_dict.get("advanced", {})
    bot_token = adv.get("telegram_bot_token", "")
    chat_id = adv.get("telegram_chat_id", "")
    if bot_token and chat_id:
        verbose = adv.get("verbose", False)
        custom_message = adv.get("telegram_message", "")
        util.send_telegram_message_async(
            bot_token, chat_id, stage, platform_name,
            verbose=verbose, custom_message=custom_message
        )
    elif bot_token or chat_id:
        debug = util.create_debug_logger(config_dict)
        debug.log("[Telegram] partial config: bot_token or chat_id is missing")


# ===== DOM Tools =====

# Assigning input.value directly updates the DOM but leaves a framework's model
# stale: Vue/Vuetify, Angular's ngModel and React all install their own value
# setter on the element and only react to changes made through the native one.
# The field then looks filled while the form still counts it as empty, so the
# submit button never unlocks.
#
# This is a fragment, not a standalone script -- paste it inside a caller's
# IIFE so nothing reaches the global scope, then call setNativeInputValue().
CONST_NATIVE_INPUT_SETTER_JS = '''
        const setNativeInputValue = (input, value) => {
            const descriptor = Object.getOwnPropertyDescriptor(
                window.HTMLInputElement.prototype, 'value');
            if (descriptor && descriptor.set) {
                descriptor.set.call(input, value);
            } else {
                input.value = value;
            }
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.dispatchEvent(new Event('change', { bubbles: true }));
            return input.value === value;
        };
'''


async def nodriver_press_button(tab, select_query):
    if tab:
        try:
            element = await tab.query_selector(select_query)
            if element:
                await element.click()
            else:
                #print("element not found:", select_query)
                pass
        except Exception as e:
            print(f"[BUTTON] click fail for {select_query}: {e}")
            pass

async def nodriver_force_check_checkbox(tab, checkbox_element):
    """force check checkbox"""
    is_finish_checkbox_click = False

    if checkbox_element:
        try:
            # Element.apply passes the element in; tab.evaluate's second
            # positional argument is await_promise, not a script argument.
            result = await checkbox_element.apply('''
                (element) => {
                    if (!element) return false;

                    // Check if already checked
                    if (element.checked) return true;

                    // Try click
                    try {
                        element.click();
                        return element.checked;
                    } catch(e) {
                        // fallback: directly set checked property
                        element.checked = true;
                        return element.checked;
                    }
                }
            ''')

            is_finish_checkbox_click = bool(result)

        except Exception as exc:
            pass

    return is_finish_checkbox_click

async def nodriver_check_checkbox_enhanced(tab, select_query, config_dict=None):
    """Tick a checkbox, falling back to setting the property when a click will not.

    click() goes through the page's handlers but never throws on a checkbox, so
    a preventDefault handler or a not-yet-interactive element is caught by
    re-reading .checked; the fallback then sets it and dispatches change.
    Returns a bool; the failure reason is only logged.
    """
    debug = util.create_debug_logger(config_dict)
    is_checkbox_checked = False

    try:
        debug.log(f"Checking checkbox: {select_query}")

        selector_js = json.dumps(select_query)
        result = await tab.evaluate(f'''
            (function() {{
                const checkbox = document.querySelector({selector_js});
                if (!checkbox) return {{ok: false, reason: 'not found'}};
                if (checkbox.checked) return {{ok: true, reason: 'already checked'}};

                checkbox.click();
                if (checkbox.checked) return {{ok: true, reason: 'click'}};

                checkbox.checked = true;
                checkbox.dispatchEvent(new Event('change', {{bubbles: true}}));
                return {{
                    ok: checkbox.checked,
                    reason: checkbox.checked ? 'forced' : 'refused'
                }};
            }})();
        ''')

        if isinstance(result, dict):
            is_checkbox_checked = bool(result.get('ok'))
            debug.log(f"Checkbox result: {is_checkbox_checked} ({result.get('reason')})")
        else:
            is_checkbox_checked = bool(result)
            debug.log(f"Checkbox result: {is_checkbox_checked}")

    except Exception as exc:
        debug.log(f"Checkbox error: {exc}")

    return is_checkbox_checked

async def nodriver_check_checkbox(tab, selector, max_retries=2):
    """
    Check a checkbox element with retry mechanism.
    Returns: True if successfully checked, False otherwise
    """
    for attempt in range(max_retries):
        try:
            # Use pure JavaScript to avoid Element serialization issues
            is_checked = await tab.evaluate(f'''
                (function() {{
                    const checkbox = document.querySelector('{selector}');
                    if (!checkbox) return false;

                    // If already checked, return true
                    if (checkbox.checked) return true;

                    // Try to click
                    try {{
                        checkbox.click();
                        return checkbox.checked;
                    }} catch(e) {{
                        // Fallback: directly set checked property
                        checkbox.checked = true;
                        return checkbox.checked;
                    }}
                }})();
            ''')

            if is_checked:
                return True

            await tab.sleep(0.1)

        except Exception as exc:
            if attempt == max_retries - 1:
                print(f"[CHECKBOX] Failed to check {selector}: {exc}")

    return False

async def nodriver_get_text_by_selector(tab, my_css_selector, attribute='innerHTML'):
    div_text = ""
    try:
        div_element = await tab.query_selector(my_css_selector)
        if div_element:
            #js_attr = await div_element.get_js_attributes()
            div_text = await div_element.get_html()

            # only this case to remove tags
            if attribute=="innerText":
                div_text = util.remove_html_tags(div_text)
    except Exception as exc:
        print("find verify textbox fail")
        pass

    return div_text

async def nodriver_check_modal_dialog_popup(tab):
    ret = False
    try:
        el_div = await tab.query_selector('div.modal-dialog > div.modal-content')
        if el_div:
            ret = True
    except Exception as exc:
        print(exc)
        pass
    return ret

def convert_remote_object(obj, depth=0):
    """
    Convert NoDriver CDP RemoteObject format to standard Python types.

    RemoteObject format:
    {
      "type": "object",
      "value": [["key1", {"type": "string", "value": "val1"}], ...]
    }

    Standard format:
    {"key1": "val1", "key2": 123, ...}
    """
    if not isinstance(obj, dict):
        return obj

    # Check if this is a RemoteObject
    if "type" in obj and "value" in obj:
        obj_type = obj.get("type")
        obj_value = obj.get("value")

        if obj_type == "object" and isinstance(obj_value, list):
            # Convert [[key, {type, value}], ...] to {key: value, ...}
            result = {}
            for item in obj_value:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    key = item[0]
                    val_obj = item[1]
                    # Recursively convert the value
                    result[key] = convert_remote_object(val_obj, depth + 1)
            return result

        elif obj_type == "number":
            return obj_value
        elif obj_type == "string":
            return obj_value
        elif obj_type == "boolean":
            return obj_value
        elif obj_type == "array" and isinstance(obj_value, list):
            return [convert_remote_object(item, depth + 1) for item in obj_value]
        else:
            return obj_value

    # Not a RemoteObject, but might contain nested RemoteObjects
    if isinstance(obj, dict):
        return {k: convert_remote_object(v, depth + 1) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [convert_remote_object(item, depth + 1) for item in obj]
    else:
        return obj

CONST_URL_EXIT_ERROR_STRINGS = [
    "server rejected WebSocket connection: HTTP 500",
    "[Errno 61] Connect call failed ('127.0.0.1',",
    "[WinError 1225] ",
]
# WebSocket connection closed normally (e.g. after purchase completed or page navigation)
# These are expected and should not be printed.
CONST_URL_SILENT_ERROR_STRINGS = [
    "no close frame received or sent",
    "no close frame sent",
    "no close frame received",
    # zendriver 0.17+ shares one websocket between tabs, so a closed tab raises
    # these instead of a websocket close.
    "target session was detached",
    "No target with given id found",
]

# A silent close is normal once or twice per navigation, but a sustained run of
# them means the CDP websocket is dead: nodriver_current_url keeps returning "",
# the main loop skips every dispatch, and the bot idles forever without ever
# quitting (issue #374). Count them so that state becomes visible.
# The main loop polls every 50ms, so 15 consecutive failures is close to a
# second of being completely unable to read the URL - well past any transient.
CONST_URL_SILENT_ERROR_REPORT_THRESHOLD = 15
CONST_URL_SILENT_ERROR_REPORT_INTERVAL = 50

_url_error_state = {"silent_count": 0, "last_error": "", "last_reported": 0,
                    "js_timeout_count": 0}

# The in-flight location.href read, kept alive across a timeout (issue #435).
# Cancelling it lets its late CDP reply hit a cancelled Future, which raises
# InvalidStateError inside zendriver's listener_loop and kills the task that
# reads the websocket; the next un-timed CDP call then waits forever and the
# instance shows as offline. One probe per tab also stops reads piling up
# while the page is frozen.
_url_probe_state = {"tab": None, "task": None}


def _drain_url_probe(task):
    """Retrieve a finished probe's exception so asyncio does not warn about it."""
    if not task.cancelled():
        task.exception()


def _get_url_probe(tab):
    probe = _url_probe_state["task"]
    # A closed websocket ends zendriver's listener without failing the replies
    # still pending, so a probe sent before the drop never finishes. A fresh
    # probe reconnects, or raises into the #374 silent-error count.
    listener = getattr(tab, "listener", None)
    listener_dead = listener is not None and not listener.running
    if probe is None or probe.done() or _url_probe_state["tab"] is not tab or listener_dead:
        probe = asyncio.ensure_future(tab.js_dumps('window.location.href'))
        probe.add_done_callback(_drain_url_probe)
        _url_probe_state.update(tab=tab, task=probe)
    return probe


def classify_url_error(str_exc):
    """Classify a nodriver_current_url exception.

    Returns:
        tuple[bool, bool]: (is_silent, is_quit_bot)
    """
    is_silent = any(s in str_exc for s in CONST_URL_SILENT_ERROR_STRINGS)
    is_quit_bot = any(s in str_exc for s in CONST_URL_EXIT_ERROR_STRINGS)
    return is_silent, is_quit_bot


def get_url_error_count():
    """Consecutive silent websocket failures seen so far (0 when healthy)."""
    return _url_error_state["silent_count"]


def get_url_js_timeout_count():
    """Times js_dumps timed out, i.e. JS execution was suspended.

    A Cloudflare full-page interstitial suspends JS the same way an alert does.
    The main loop only reports this counter in its [URL DIAG] log line; it does
    not trigger a new Cloudflare check.
    """
    return _url_error_state["js_timeout_count"]


def record_url_silent_error(str_exc):
    """Accumulate a silent failure; report only at the threshold and interval.

    Returns:
        bool: True when the caller should surface the error to the user.
    """
    _url_error_state["silent_count"] += 1
    _url_error_state["last_error"] = str_exc

    count = _url_error_state["silent_count"]
    if count < CONST_URL_SILENT_ERROR_REPORT_THRESHOLD:
        return False

    last_reported = _url_error_state["last_reported"]
    if last_reported == 0:
        _url_error_state["last_reported"] = count
        return True
    if count - last_reported >= CONST_URL_SILENT_ERROR_REPORT_INTERVAL:
        _url_error_state["last_reported"] = count
        return True
    return False


def reset_url_error_state():
    """Clear the counter. Returns how many failures were pending (0 if none)."""
    recovered = _url_error_state["silent_count"]
    _url_error_state["silent_count"] = 0
    _url_error_state["last_error"] = ""
    _url_error_state["last_reported"] = 0
    return recovered


async def nodriver_current_url(tab, config_dict=None):
    debug = util.create_debug_logger(config_dict)
    is_quit_bot = False

    url = ""
    if tab:
        url_dict = {}
        try:
            # shield: a timeout must not cancel the probe (see _url_probe_state)
            url_dict = await asyncio.wait_for(
                asyncio.shield(_get_url_probe(tab)), timeout=5.0
            )
        except asyncio.TimeoutError:
            # js_dumps blocks when JS execution is suspended (alert dialog,
            # navigation, tab throttling, or a Cloudflare full-page interstitial)
            # tab.target.url is a CDP-cached value that never requires JS execution
            _url_error_state["js_timeout_count"] += 1
            url = tab.target.url if hasattr(tab, 'target') and tab.target else ""
            # [URL DIAG] Step 0: surface the otherwise-invisible suspended-JS path.
            # Naturally rate-limited (this branch costs ~5s per hit).
            debug.log(f"[URL DIAG] js_dumps timed out (5s); fallback target.url={url!r}")
            return url, is_quit_bot
        except Exception as exc:
            str_exc = ""
            try:
                str_exc = str(exc)
            except Exception as exc2:
                pass
            is_silent, is_exit_error = classify_url_error(str_exc)
            if is_exit_error:
                is_quit_bot = True
            if not is_silent:
                print(exc)
            # [URL DIAG] Step 0: a stale/dead tab target surfaces here (not as timeout).
            # Expected websocket-close errors (silent list) flood the log when the page
            # is closed while the loop still polls; the throttled empty-url log in the
            # main loop keeps surfacing that state, so skip the per-poll DIAG line.
            if not is_silent:
                target_url_now = getattr(getattr(tab, 'target', None), 'url', None)
                debug.log(f"[URL DIAG] js_dumps error; target.url={target_url_now!r}; exc={str_exc[:120]!r}")
            elif record_url_silent_error(str_exc):
                # print() rather than debug.log(): this is an actionable failure
                # the user must see even with verbose off. Behaviour is unchanged
                # on purpose - no auto-reconnect, no forced quit - so the user
                # decides what to do (issue #374).
                count = get_url_error_count()
                print(f"[URL ERROR] Browser connection lost: {count} consecutive "
                      f"websocket failures ({str_exc[:80]}).")
                print("[URL ERROR] The bot cannot read the page URL and will keep "
                      "idling. Please close the browser and restart the bot.")

        url_array = []
        if url_dict:
            for k in url_dict:
                if k.isnumeric():
                    if "0" in url_dict[k]:
                        url_array.append(url_dict[k]["0"])
            url = ''.join(url_array)

        if len(url) > 0:
            recovered = reset_url_error_state()
            if recovered > 0:
                debug.log(f"[URL DIAG] websocket recovered after {recovered} silent errors")
    return url, is_quit_bot

async def nodriver_resize_window(tab, config_dict):
    if len(config_dict["advanced"]["window_size"]) > 0:
        if "," in config_dict["advanced"]["window_size"]:
            size_array = config_dict["advanced"]["window_size"].split(",")
            position_left = 0
            if len(size_array) >= 3:
                position_left = int(size_array[0]) * int(size_array[2])
            #tab = await driver.main_tab()
            if tab:
                await tab.set_window_size(left=position_left, top=30, width=int(size_array[0]), height=int(size_array[1]))


# ===== Cloudflare Handling =====

async def detect_cloudflare_challenge(tab, show_debug=False):
    """
    Detect Cloudflare challenge page (Turnstile widget or full-page interstitial).

    Three-layer detection:
    1. CDP Target: check for iframe target with challenges.cloudflare.com (most reliable)
    2. JS DOM query: iframe or .cf-turnstile (fast but misses shadow DOM iframes)
    3. HTML keywords: full-page CF interstitial indicators (fallback)

    Returns:
        bool: True if Cloudflare challenge detected
    """
    debug = util.create_debug_logger(enabled=show_debug)
    try:
        # Layer 1: CDP Target detection (most reliable - finds iframes invisible to JS)
        try:
            targets = await tab.send(cdp.target.get_targets())
            for t in targets:
                url_str = str(t.url) if t.url else ""
                if "challenges.cloudflare" in url_str:
                    debug.log("[CF DETECT] Cloudflare target found via CDP")
                    return True
        except Exception:
            pass

        # Layer 2: JS DOM detection (fast, catches some cases)
        try:
            cf_dom = await tab.evaluate(
                '!!(document.querySelector(\'iframe[src*="challenges.cloudflare.com"]\')'
                ' || document.querySelector(\'.cf-turnstile\'))'
            )
            if cf_dom:
                debug.log("[CF DETECT] Cloudflare DOM element found")
                return True
        except Exception:
            pass

        # Layer 3: HTML keyword detection (full-page interstitial fallback)
        html_content = await tab.get_content()
        if not html_content:
            return False

        html_lower = html_content.lower()

        # Note: "cloudflare" alone is too broad (matches CDN/analytics scripts)
        cloudflare_indicators = [
            "cf-browser-verification",
            "cf-challenge-running",
            "cf-spinner-allow-5-secs",
            "checking your browser",
            "please wait while we verify",
            "verify you are human",
        ]

        detected = any(indicator in html_lower for indicator in cloudflare_indicators)
        if detected:
            debug.log("[CF DETECT] Cloudflare keywords found in HTML")
        return detected

    except Exception as exc:
        debug.log(f"Cloudflare detection error: {exc}")
        return False

def _find_cf_iframe_in_dom(node, depth=0):
    """Walk pierced DOM tree to find Cloudflare Turnstile iframe node.

    Returns (node_id, src) if found, else (None, None).
    """
    name = (node.node_name or "").upper()
    attrs = {}
    if node.attributes:
        for i in range(0, len(node.attributes), 2):
            if i + 1 < len(node.attributes):
                attrs[node.attributes[i]] = node.attributes[i + 1]

    if name == "IFRAME":
        src = attrs.get("src", "")
        title = attrs.get("title", "")
        if "challenges.cloudflare" in src or "challenges.cloudflare" in title:
            return (node.node_id, src)

    # Recurse: children, shadow roots, content documents
    for child_list in [node.children, node.shadow_roots]:
        if child_list:
            for child in child_list:
                result = _find_cf_iframe_in_dom(child, depth + 1)
                if result[0]:
                    return result
    if node.content_document:
        result = _find_cf_iframe_in_dom(node.content_document, depth + 1)
        if result[0]:
            return result

    return (None, None)


async def cdp_click_at(tab, x, y):
    """Dispatch CDP mousePressed + mouseReleased at (x, y).

    buttons is the bitmask of what is held down at that instant: 1 while
    pressed, 0 once released. zendriver 0.15.3 sends 1 for both, which upstream
    corrected in cdpdriver/zendriver#267 after page scripts were observed
    reading the stale state -- and omitting it entirely, as this used to, is
    worse than either.

    force mirrors PointerEvent.pressure, which a real mouse reports as 0.5
    while down and 0 when up. Leaving it unset makes every synthetic click
    pressureless, which is exactly the kind of signal a challenge script scores.
    """
    await tab.send(cdp.input_.dispatch_mouse_event(
        type_="mousePressed", x=x, y=y,
        button=cdp.input_.MouseButton("left"),
        buttons=1, click_count=1, force=0.5,
    ))
    await tab.sleep(0.05)
    await tab.send(cdp.input_.dispatch_mouse_event(
        type_="mouseReleased", x=x, y=y,
        button=cdp.input_.MouseButton("left"),
        buttons=0, click_count=1, force=0.0,
    ))


async def solve_turnstile_checkbox(tab, show_debug=False):
    """Click the Turnstile checkbox after locating its iframe through CDP.

    The iframe is invisible to document.querySelector -- only
    DOM.getDocument(pierce=True) reaches it -- so the coordinates cannot come
    from getBoundingClientRect. On a KKTIX login form, for instance, the
    .cf-turnstile container is the full width of the form and says nothing
    about where the checkbox actually sits.

    Returns True when a click was dispatched. That is deliberately not a claim
    that the challenge passed: a full-page interstitial and an embedded widget
    prove success in different ways, so verification stays with the caller.
    """
    debug = util.create_debug_logger(enabled=show_debug)

    try:
        doc = await tab.send(cdp.dom.get_document(depth=-1, pierce=True))
        node_id, _src = _find_cf_iframe_in_dom(doc)
        if not node_id:
            return False

        debug.log(f"[TURNSTILE] Found iframe via DOM pierce (nodeId={node_id})")

        # Coordinates are viewport-relative, so a widget below the fold would
        # otherwise resolve to whatever happens to sit at those coordinates.
        try:
            await tab.send(cdp.dom.scroll_into_view_if_needed(node_id=node_id))
        except Exception as scroll_exc:
            debug.log(f"[TURNSTILE] Scroll into view failed, using current position: {scroll_exc}")

        box = await tab.send(cdp.dom.get_box_model(node_id=node_id))
        if not (box and box.content):
            debug.log("[TURNSTILE] Box model unavailable for the iframe")
            return False

        # content quad: 4 points [x1,y1, x2,y2, x3,y3, x4,y4]. Take min/max
        # rather than assuming quad[0] is the top-left corner -- the quad is
        # not guaranteed to be axis-aligned.
        quad = box.content
        if len(quad) < 8:
            debug.log(f"[TURNSTILE] Unexpected quad length: {len(quad)}")
            return False

        xs = quad[0::2]
        ys = quad[1::2]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        width = max_x - min_x
        height = max_y - min_y

        click_x = min_x + width * CONST_TURNSTILE_CHECKBOX_X_RATIO
        click_y = min_y + height / 2

        debug.log(f"[TURNSTILE] CDP click at ({click_x:.0f}, {click_y:.0f}), "
                  f"widget size: {width:.0f}x{height:.0f}")
        await cdp_click_at(tab, click_x, click_y)
        return True

    except Exception as exc:
        debug.log(f"[TURNSTILE] DOM pierce click failed: {exc}")
        return False


# Turnstile usually writes into cf-turnstile-response, but some challenges use
# the underscored cf_challenge_response instead -- zendriver's verify_cf checks
# both, and checking only the first would read a solved challenge as unsolved.
CONST_TURNSTILE_RESPONSE_STATE_JS = '''
    (function() {
        const selectors = [
            'input[name="cf-turnstile-response"]',
            'input[name="cf_challenge_response"]'
        ];
        for (const selector of selectors) {
            const el = document.querySelector(selector);
            if (el) return { present: true, value: el.value || '' };
        }
        return { present: false, value: '' };
    })();
'''


async def read_turnstile_response(tab):
    """Return (field_present, token_value) for the Turnstile response input.

    Raises nothing: a navigating page makes evaluate throw, and to this
    function that is simply "unknown right now".
    """
    try:
        state = await tab.evaluate(CONST_TURNSTILE_RESPONSE_STATE_JS)
    except Exception:
        return None, ""
    if not isinstance(state, dict):
        return None, ""
    return bool(state.get('present')), (state.get('value') or "")


async def has_turnstile_token_field(tab):
    """True when the page carries a Turnstile response field."""
    present, _value = await read_turnstile_response(tab)
    return bool(present)


async def wait_for_turnstile_token(tab, timeout=None, interval=None, show_debug=False):
    """Poll the embedded Turnstile response field until it holds a real token.

    Returns the token, or "" if none arrived in time. This is the only reliable
    proof that an embedded widget was solved: the CDP target outlives a solved
    Turnstile, and the HTML indicators that mark an active challenge never
    appear on an embedded widget at all -- so checking those would report
    success the moment the click was dispatched, solved or not.
    """
    debug = util.create_debug_logger(enabled=show_debug)

    if timeout is None:
        timeout = CLOUDFLARE_TOKEN_WAIT
    if interval is None:
        interval = CLOUDFLARE_TOKEN_POLL

    # Read before sleeping: a managed widget can already be solved by the time
    # anyone asks, and waiting out an interval to discover that is pure delay.
    waited = 0.0
    while True:
        _present, token = await read_turnstile_response(tab)
        if len(token) > CONST_TURNSTILE_MIN_TOKEN_LENGTH:
            debug.log(f"[TURNSTILE] Token received (len={len(token)}) after {waited:.2f}s")
            return token

        if waited >= timeout:
            break
        await tab.sleep(interval)
        waited += interval

    debug.log(f"[TURNSTILE] No token within {timeout}s")
    return ""


async def wait_for_challenge_cleared(tab, show_debug=False, timeout=None, interval=None):
    """Wait until a dispatched Turnstile click is proven to have worked.

    Three separate things count as proof, because the two shapes of challenge
    finish differently and one of them is a navigation:

        token filled        the widget was solved in place (embedded form)
        field disappeared   the page moved on
        URL changed         same thing, seen from the other side

    Waiting only for a token is what made a full-page interstitial look like a
    failure: it clears by navigating away, so the token never arrives on the
    document being polled. Reporting failure there also triggered a reload,
    which threw away a challenge that had in fact just been passed.

    Returns True on any of the three, False on timeout.
    """
    debug = util.create_debug_logger(enabled=show_debug)

    if timeout is None:
        timeout = CLOUDFLARE_TOKEN_WAIT
    if interval is None:
        interval = CLOUDFLARE_TOKEN_POLL

    start_present, _start_token = await read_turnstile_response(tab)
    start_url = await nodriver_current_url_safe(tab)

    waited = 0.0
    while True:
        present, token = await read_turnstile_response(tab)

        if len(token) > CONST_TURNSTILE_MIN_TOKEN_LENGTH:
            debug.log(f"[TURNSTILE] Solved: token received (len={len(token)}) after {waited:.2f}s")
            return True

        if start_present and present is False:
            debug.log(f"[TURNSTILE] Solved: challenge field is gone after {waited:.2f}s")
            return True

        current_url = await nodriver_current_url_safe(tab)
        if start_url and current_url and current_url != start_url:
            debug.log(f"[TURNSTILE] Solved: page left the challenge after {waited:.2f}s "
                      f"({current_url})")
            return True

        if waited >= timeout:
            break
        await tab.sleep(interval)
        waited += interval

    debug.log(f"[TURNSTILE] No sign the challenge cleared within {timeout}s")
    return False


async def nodriver_current_url_safe(tab):
    """window.location.href, or "" while the page is mid-navigation."""
    try:
        url = await tab.evaluate('window.location.href')
    except Exception:
        return ""
    return url if isinstance(url, str) else ""


async def handle_cloudflare_challenge(tab, config_dict, max_retry=None):
    """
    Handle Cloudflare Turnstile challenge.

    Strategy (per attempt, in order):
    1. CDP DOM pierce: find iframe via DOM.getDocument(pierce=True) + getBoxModel for position
    2. Text label positioning: find surrounding text, calculate checkbox offset
    3. verify_cf fallback: nodriver built-in template matching (least reliable)

    Args:
        tab: nodriver tab object
        config_dict: settings dict
        max_retry: max retries (default: CLOUDFLARE_MAX_RETRY)

    Returns:
        bool: True if challenge bypassed successfully
    """
    max_retry = max_retry or CLOUDFLARE_MAX_RETRY

    cf_debug = (config_dict.get("advanced", {}).get("verbose", False) or
                CLOUDFLARE_BYPASS_MODE == "debug")

    debug = util.create_debug_logger(enabled=cf_debug)
    debug.log("[CLOUDFLARE] Starting to handle Cloudflare challenge...")

    for retry_count in range(max_retry):
        try:
            if retry_count > 0:
                debug.log(f"[CLOUDFLARE] Retry attempt {retry_count}...")
                await tab.sleep(3 + retry_count)

            # Method 1: CDP DOM pierce + getBoxModel (most precise)
            clicked = await solve_turnstile_checkbox(tab, show_debug=cf_debug)

            # Method 2: Text label positioning (proven on real CF pages)
            if not clicked:
                try:
                    label_raw = await tab.evaluate('''
                        (function() {
                            var labels = [
                                "let us know you are human",
                                "verify you are human",
                                "confirm you are human"
                            ];
                            var all = document.querySelectorAll('*');
                            for (var i = 0; i < all.length; i++) {
                                var t = (all[i].textContent || '').trim();
                                var tl = t.toLowerCase();
                                var matched = false;
                                for (var j = 0; j < labels.length; j++) {
                                    if (tl === labels[j] || tl.indexOf(labels[j]) === 0) {
                                        matched = true;
                                        break;
                                    }
                                }
                                if (!matched) {
                                    var cjk = [
                                        "\u8acb\u8b93\u6211\u5011\u77e5\u9053\u60a8\u662f\u4eba\u985e",
                                        "\u9a57\u8b49\u60a8\u662f\u4eba\u985e",
                                        "\u4eba\u9593\u3067\u3042\u308b\u3053\u3068\u3092\u78ba\u8a8d"
                                    ];
                                    for (var k = 0; k < cjk.length; k++) {
                                        if (t.indexOf(cjk[k]) >= 0) {
                                            matched = true;
                                            break;
                                        }
                                    }
                                }
                                if (matched) {
                                    var r = all[i].getBoundingClientRect();
                                    if (r.height > 0 && r.height < 50 && r.width > 50) {
                                        return JSON.stringify({x: r.x, y: r.y, h: r.height});
                                    }
                                }
                            }
                            return null;
                        })()
                    ''')
                    if label_raw:
                        label_info = label_raw
                        if isinstance(label_raw, str):
                            label_info = json.loads(label_raw)
                        if isinstance(label_info, dict) and "x" in label_info:
                            # Turnstile widget is below the label
                            # Checkbox at ~30px from left, ~32px below label bottom
                            click_x = label_info["x"] + 30
                            click_y = label_info["y"] + label_info["h"] + 32
                            debug.log(f"[CLOUDFLARE] CDP click via text label at ({click_x:.0f}, {click_y:.0f})")
                            await cdp_click_at(tab, click_x, click_y)
                            clicked = True
                except Exception as exc:
                    debug.log(f"[CLOUDFLARE] Text label method failed: {exc}")

            # Method 3: Fallback - verify_cf template matching
            if not clicked:
                try:
                    cf_template_result = await util.verify_cf_with_templates(tab, show_debug=cf_debug)
                    if cf_template_result:
                        debug.log("[CLOUDFLARE] verify_cf_with_templates succeeded (fallback)")
                        clicked = True
                    else:
                        debug.log("[CLOUDFLARE] verify_cf_with_templates failed (fallback)")
                except Exception:
                    pass

            wait_time = CLOUDFLARE_WAIT_TIME + (retry_count * 2)

            # Verify the challenge actually cleared. Do not try to classify the
            # challenge first: a token field is present on both an embedded
            # widget and a full-page interstitial, but only the former fills it
            # -- the latter clears by navigating away. Classifying on that field
            # made every interstitial look like a failure, and the failure then
            # triggered a reload that discarded a challenge which had just been
            # passed. wait_for_challenge_cleared accepts whichever proof arrives.
            if clicked:
                if await wait_for_challenge_cleared(tab, show_debug=cf_debug):
                    debug.log("[CLOUDFLARE] Challenge bypassed successfully")
                    return True
            else:
                # No click dispatched; use full detection
                await tab.sleep(wait_time)
                if not await detect_cloudflare_challenge(tab, cf_debug):
                    debug.log("[CLOUDFLARE] Challenge resolved (no click needed)")
                    return True

            debug.log(f"[CLOUDFLARE] Attempt {retry_count + 1} unsuccessful")

            # Deliberately no reload here. Reloading a challenge that is still
            # settling restarts it, and on a transit interstitial it can throw
            # away a pass that had already been granted. Let the outer retry
            # click again instead.

        except Exception as exc:
            debug.log(f"[CLOUDFLARE] Error during processing: {exc}")

    debug.log("[CLOUDFLARE] Challenge handling failed, max retries reached")
    return False


# ===== Pause Mechanism =====

async def check_and_handle_pause(config_dict=None):
    """check pause file and handle pause state

    Per-instance: each instance only checks its own pause file
    (default instance maps to the legacy root-level file).
    """
    if os.path.exists(util.get_instance_state_path(CONST_MAXBOT_INT28_FILE)):
        return True
    return False

async def check_and_handle_quit(config_dict=None):
    """check stop file and signal instance termination

    Per-instance: each instance only checks its own stop file
    (default instance maps to the legacy root-level file). The main
    loop sets is_quit_bot on a hit, reusing the existing clean
    shutdown path (driver.stop + break).
    """
    if os.path.exists(util.get_instance_state_path(CONST_MAXBOT_INT28_QUIT_FILE)):
        return True
    return False

# === Enhanced pause check functions ===
# For NoDriver pause responsiveness close to Chrome version:
# 1. sleep_with_pause_check: tab.sleep() with pause check
# 2. asyncio_sleep_with_pause_check: asyncio.sleep() with pause check
# 3. evaluate_with_pause_check: JavaScript execution with pause check
# 4. with_pause_check: task wrapper with pause interrupt support

async def sleep_with_pause_check(tab, seconds, config_dict=None):
    """delay with pause state check"""
    if await check_and_handle_pause(config_dict):
        return True  # paused
    await tab.sleep(seconds)
    return False  # not paused

async def asyncio_sleep_with_pause_check(seconds, config_dict=None):
    """asyncio.sleep with pause state check"""
    if await check_and_handle_pause(config_dict):
        return True  # paused
    await asyncio.sleep(seconds)
    return False  # not paused

_reload_disabled_logged_tags = set()


def is_page_reload_enabled(config_dict, debug, log_tag):
    """True when auto_reload_page_interval allows a polling reload.

    The settings page defines 0 as "disable auto reload" (issue #396). Guard
    every reload that only retries because nothing could be selected; without
    it a value <= 0 skips just the wait and reloads once per main-loop pass.
    Recovery reloads (error page, refused order) do not use this check.
    A non-numeric value (hand-edited settings) counts as disabled.
    The skip is logged once per call site until that site reloads again.
    """
    interval = config_dict.get("advanced", {}).get("auto_reload_page_interval", 0)
    if isinstance(interval, (int, float)) and interval > 0:
        _reload_disabled_logged_tags.discard(log_tag)
        return True
    if debug.enabled and log_tag not in _reload_disabled_logged_tags:
        debug.log(f"[{log_tag}] auto_reload_page_interval={interval!r}, page reload disabled, staying on this page")
        _reload_disabled_logged_tags.add(log_tag)
    return False


async def wait_before_reload(tab, seconds, config_dict=None):
    """Wait out the reload interval; return False when the reload must be skipped.

    A plain sleep reloads whatever page is open when it ends, including the one
    the user reached by hand meanwhile (#376), and ignores a pause.
    """
    start_url = tab.target.url
    deadline = time.monotonic() + seconds
    for _ in range(math.ceil(seconds / CONST_RELOAD_WAIT_POLL_SEC)):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        await asyncio.sleep(min(CONST_RELOAD_WAIT_POLL_SEC, remaining))
        if tab.target.url != start_url or await check_and_handle_pause(config_dict):
            return False
    return True

async def evaluate_with_pause_check(tab, javascript_code, config_dict=None):
    """execute JavaScript with pause state check"""
    if await check_and_handle_pause(config_dict):
        return None  # paused, return None
    try:
        result = await tab.evaluate(javascript_code)
        return result
    except Exception as exc:
        # Always print JS execution errors for debugging
        print(f"[JS ERROR] JavaScript execution failed: {exc}")
        traceback.print_exc()
        return None

async def with_pause_check(task_func, config_dict, *args, **kwargs):
    """wrapper function with pause interrupt support"""
    # Check pause state once first
    if await check_and_handle_pause(config_dict):
        return None

    # Create task but don't await immediately
    task = asyncio.create_task(task_func(*args, **kwargs))

    # Periodically check pause state during task execution
    while not task.done():
        if await check_and_handle_pause(config_dict):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            return None
        await asyncio.sleep(0.05)  # check every 50ms

    return await task


# ===== Browser Initialization =====

def get_nodriver_browser_args():
    """
    Get nodriver browser args.
    Based on verified args that pass Cloudflare checks.
    """
    # Browser args verified to pass Cloudflare checks
    browser_args = [
        "--disable-animations",
        "--disable-app-info-dialog-mac",
        "--disable-background-networking",
        "--disable-backgrounding-occluded-windows",
        "--disable-breakpad",
        "--disable-component-update",
        "--disable-default-apps",
        "--disable-dev-shm-usage",
        "--disable-device-discovery-notifications",
        "--disable-dinosaur-easter-egg",
        "--disable-domain-reliability",
        "--disable-features=IsolateOrigins,site-per-process,TranslateUI",
        "--disable-infobars",
        "--disable-logging",
        "--disable-login-animations",
        "--disable-login-screen-apps",
        # No --disable-notifications: it removes window.Notification/PushManager,
        # which a normal Chrome always has. Prefs already deny notifications.
        "--disable-password-generation",
        "--disable-popup-blocking",
        "--disable-renderer-backgrounding",
        "--disable-session-crashed-bubble",
        "--disable-smooth-scrolling",
        "--disable-suggestions-ui",
        "--disable-sync",
        "--disable-translate",
        "--hide-crash-restore-bubble",
        "--homepage=about:blank",
        "--no-default-browser-check",
        "--no-first-run",
        "--no-pings",
        "--no-service-autorun",
        "--password-store=basic",
        # Note: --remote-debugging-host is managed by Config(host=...) when MCP debug is enabled
        "--lang=zh-TW",
    ]

    # Expert mode: cautiously add high-risk args
    if CLOUDFLARE_ENABLE_EXPERT_MODE:
        # Warning: these args may increase detection risk but provide stronger bypass
        expert_args = [
            "--no-sandbox",  # needed in some environments, detection risk
            "--disable-web-security",  # high risk but effective
        ]
        browser_args.extend(expert_args)

    return browser_args

def get_extension_config(config_dict, args=None):
    sandbox=True
    browser_args = get_nodriver_browser_args()
    if len(config_dict["advanced"]["proxy_server_port"]) > 2:
        browser_args.append('--proxy-server=%s' % config_dict["advanced"]["proxy_server_port"])

    # MCP connect mode: Connect to existing Chrome instance (for MCP integration)
    # This allows NoDriver to attach to a Chrome started with --remote-debugging-port
    mcp_connect_port = None
    if args and hasattr(args, 'mcp_connect') and args.mcp_connect:
        mcp_connect_port = args.mcp_connect

    if mcp_connect_port:
        # Connect to existing Chrome (NoDriver will NOT start a new browser)
        print(f"[MCP CONNECT] Connecting to existing Chrome on port {mcp_connect_port}")
        print(f"[MCP CONNECT] Make sure Chrome is running with: --remote-debugging-port={mcp_connect_port}")
        conf = Config(
            host="127.0.0.1",
            port=mcp_connect_port,
            headless=config_dict["advanced"]["headless"]
        )
        # Note: When connecting to existing browser, extensions cannot be loaded
        return conf

    # MCP debug mode: NoDriver uses dynamic CDP port, we output actual port after browser starts
    # Note: NoDriver limitation - cannot use fixed port (browser.py:357-361 treats host+port as
    # "connect to existing browser" mode). We just mark that MCP debug is requested here.
    # The actual port will be printed in main() after browser starts.
    mcp_debug_enabled = False
    if args and hasattr(args, 'mcp_debug') and args.mcp_debug:
        mcp_debug_enabled = True
        print("[MCP DEBUG] Mode enabled - actual port will be shown after browser starts")
    elif config_dict["advanced"].get("mcp_debug_port", 0) > 0:
        mcp_debug_enabled = True
        print("[MCP DEBUG] Mode enabled (via settings.json) - actual port will be shown after browser starts")

    # Ensure Chrome is available (download if needed)
    # This fixes Issue #236: NoDriver fails when Chrome is not installed
    app_root = util.get_app_root()
    webdriver_dir = os.path.join(app_root, "webdriver")
    chrome_path = chrome_downloader.ensure_chrome_available(download_dir=webdriver_dir)
    if not chrome_path:
        print("[ERROR] Chrome not found and download failed.")
        print("[ERROR] Please install Chrome manually or check your internet connection.")
        raise FileNotFoundError("Could not find or download Chrome browser")

    # Normal mode: auto-detect (host=None, port=None) to let NoDriver start the browser
    conf = Config(browser_args=browser_args, sandbox=sandbox, headless=config_dict["advanced"]["headless"], browser_executable_path=chrome_path,
                  screen=CONST_HEADLESS_SCREEN)
    if sys.platform != "win32":
        # zendriver gives up after 10 x 0.25s, too soon for a slow Chrome start
        # (#417). Windows needs ~2s to refuse each try, so its 10 are enough.
        conf.browser_connection_max_tries = CONST_BROWSER_CONNECT_MAX_TRIES
    return conf

def nodriver_overwrite_prefs(conf):
    #print(conf.user_data_dir)
    prefs_filepath = os.path.join(conf.user_data_dir,"Default")
    if not os.path.exists(prefs_filepath):
        os.mkdir(prefs_filepath)
    prefs_filepath = os.path.join(prefs_filepath,"Preferences")

    prefs_dict = {
        "credentials_enable_service": False,
        "ack_existing_ntp_extensions": False,
        "translate":{"enabled": False}}
    prefs_dict["in_product_help"]={}
    prefs_dict["in_product_help"]["snoozed_feature"]={}
    prefs_dict["in_product_help"]["snoozed_feature"]["IPH_LiveCaption"]={}
    prefs_dict["in_product_help"]["snoozed_feature"]["IPH_LiveCaption"]["is_dismissed"]=True
    prefs_dict["in_product_help"]["snoozed_feature"]["IPH_LiveCaption"]["last_dismissed_by"]=4
    prefs_dict["media_router"]={}
    prefs_dict["media_router"]["show_cast_sessions_started_by_other_devices"]={}
    prefs_dict["media_router"]["show_cast_sessions_started_by_other_devices"]["enabled"]=False
    prefs_dict["net"]={}
    prefs_dict["net"]["network_prediction_options"]=3
    prefs_dict["privacy_guide"]={}
    prefs_dict["privacy_guide"]["viewed"]=True
    prefs_dict["privacy_sandbox"]={}
    prefs_dict["privacy_sandbox"]["first_party_sets_enabled"]=False
    prefs_dict["profile"]={}
    #prefs_dict["profile"]["cookie_controls_mode"]=1
    prefs_dict["profile"]["default_content_setting_values"]={}
    prefs_dict["profile"]["default_content_setting_values"]["notifications"]=2
    prefs_dict["profile"]["default_content_setting_values"]["sound"]=2
    prefs_dict["profile"]["name"]="Person 1"  # Use Chrome's default profile name to avoid fingerprinting
    prefs_dict["profile"]["password_manager_enabled"]=False
    prefs_dict["safebrowsing"]={}
    prefs_dict["safebrowsing"]["enabled"]=False
    prefs_dict["safebrowsing"]["enhanced"]=False
    prefs_dict["sync"]={}
    prefs_dict["sync"]["autofill_wallet_import_enabled_migrated"]=False

    json_str = json.dumps(prefs_dict)
    with open(prefs_filepath, 'w') as outfile:
        outfile.write(json_str)

    state_filepath = os.path.join(conf.user_data_dir,"Local State")
    state_dict = {}
    state_dict["performance_tuning"]={}
    state_dict["performance_tuning"]["high_efficiency_mode"]={}
    state_dict["performance_tuning"]["high_efficiency_mode"]["state"]=1
    state_dict["browser"]={}
    state_dict["browser"]["enabled_labs_experiments"]=[
        "history-journeys@4",
        "memory-saver-multi-state-mode@1",
        "modal-memory-saver@1",
        "read-anything@2"
    ]
    state_dict["dns_over_https"]={}
    state_dict["dns_over_https"]["mode"]="off"
    json_str = json.dumps(state_dict)
    with open(state_filepath, 'w') as outfile:
        outfile.write(json_str)


_NATIVE_CLIENT_HINTS_JS = """(async () => {
    const d = navigator.userAgentData;
    if (!d) return null;
    const h = await d.getHighEntropyValues(['architecture', 'bitness', 'model',
        'platformVersion', 'fullVersionList', 'wow64', 'formFactors']);
    return {ua: navigator.userAgent, h: h};
})()"""


class _MatchNotInTree(Exception):
    """Chrome matched a node that is newer than the document tree of the query."""

    def __init__(self, found, doc):
        super().__init__()
        self.found = found
        self.doc = doc


class _ChangeTolerantTab(zendriver_tab.Tab):
    """Tab whose CSS queries find elements while the page is changing.

    zendriver 0.18.1 (cdpdriver/zendriver#298) caches the document tree and drops
    it on every DOM event. When an event lands while DOM.querySelector is in
    flight, query_selector() has a match but no tree to look it up in, and returns
    None. When a match is newer than the tree, the tree is fetched again, but
    DOM.getDocument renumbers every node, so the old ids match nothing:
    query_selector() returns None and query_selector_all() returns []. Seen on
    0.20.1; main was the same on 2026-12-27.

    Here ids are looked up in the tree the query ran against, and only a match
    missing from it repeats the query. An absent element is never retried.
    select(), select_all() and wait_for() call these two methods. Queries with a
    `_node` (Element.query_selector) do not use the cache and stay as they are.
    """

    def _index_of(self, doc):
        if self._dom_index is not None and self._dom_doc is doc:
            return self._dom_index
        return zendriver_util.build_node_index(doc)

    async def _resolve_node(self, node_id, doc, _node):
        if _node:
            return await super()._resolve_node(node_id, doc, _node)
        node = self._index_of(doc).get(node_id)
        if node is None:
            raise _MatchNotInTree([], doc)
        return node, doc

    async def _resolve_nodes(self, node_ids, doc, _node, content_doc_nodes):
        if _node:
            return await super()._resolve_nodes(node_ids, doc, _node, content_doc_nodes)
        index = self._index_of(doc)
        found = [index[node_id] for node_id in node_ids if node_id in index]
        if len(found) < len(node_ids):
            raise _MatchNotInTree(found, doc)
        return found, doc

    async def query_selector(self, selector, _node=None):
        if _node:
            return await super().query_selector(selector, _node)
        for _ in range(CONST_QUERY_MAX_TRIES):
            try:
                return await super().query_selector(selector)
            except _MatchNotInTree:
                self._invalidate_dom_document()
        return None

    async def query_selector_all(self, selector, _node=None, _include_frames=False):
        if _node:
            return await super().query_selector_all(selector, _node, _include_frames)
        newest = None
        for _ in range(CONST_QUERY_MAX_TRIES):
            try:
                return await super().query_selector_all(selector, None, _include_frames)
            except _MatchNotInTree as exc:
                newest = exc
                self._invalidate_dom_document()
        # Still growing: return the known matches, as zendriver 0.16.0 did.
        return [zendriver_element.create(node, self, newest.doc) for node in newest.found]


def install_change_tolerant_tab():
    """Make zendriver create _ChangeTolerantTab for every tab. Call before uc.start().

    Browser._create_tab, the only place that creates tabs (0.20.1), reads this
    module attribute, so popups, new tabs and out-of-process iframes are covered.
    Assigning methods on Tab itself is refused by its metaclass. Remove once
    test_upstream_still_needs_the_workaround fails after a zendriver upgrade.
    """
    zendriver_tab.Tab = _ChangeTolerantTab


async def nodriver_fix_headless_client_hints(driver, tab, config_dict):
    """Headless only. Give this tab, its workers and later tabs the browser's
    native Client Hints. zendriver 0.18+ (PR #293, #297) keeps them on pages, but
    its override carries no brands, so workers report an empty list while the page
    does not (seen on 0.20.1, same code on main 2026-12-22). Can go once workers
    match without it. Re-verify after upgrading zendriver."""
    debug = util.create_debug_logger(config_dict)
    # Leave driver.config.headless alone: zendriver reads it per Connection and
    # patches each tab's UA on its first send (_prepare_headless, guarded by the
    # per-connection _prep_headless_done). Clearing it would leave tabs opened
    # later (Cityline switches to a site-opened tab) with a HeadlessChrome UA.
    # On this tab that patch runs before the first _send below, so the override
    # sent here is the one that stays.

    async def _send(cmd):
        return await asyncio.wait_for(asyncio.shield(tab.send(cmd)), 10)

    # Reading the native hints needs the override cleared, which exposes
    # "HeadlessChrome" until a new override lands. Hold the replacement UA
    # first, so a failure below can always put a Headless-free UA back.
    fallback_ua = await _native_user_agent(tab, _send)
    if not fallback_ua:
        debug.log("[HEADLESS] Native UA unavailable, Client Hints left as zendriver set them")
        return False

    info = None
    try:
        await _send(cdp.network.set_user_agent_override(user_agent=""))
        info = await _read_native_client_hints(tab)
        h = info.get("h") if isinstance(info, dict) else None
        if h and h.get("brands"):
            def _brands(items):
                return [cdp.emulation.UserAgentBrandVersion(brand=i["brand"], version=i["version"]) for i in items]

            metadata = cdp.emulation.UserAgentMetadata(
                platform=h["platform"], platform_version=h["platformVersion"],
                architecture=h["architecture"], model=h["model"], mobile=h["mobile"],
                brands=_brands(h["brands"]), full_version_list=_brands(h["fullVersionList"]),
                bitness=h.get("bitness"), wow64=h.get("wow64"), form_factors=h.get("formFactors"))
            user_agent = info["ua"].replace("HeadlessChrome", "Chrome")
            # zendriver 0.18+ also overrides workers and later tabs, from this private
            # attribute, without brands: workers then report an empty list (0.20.1).
            driver._headless_user_agent = (user_agent, metadata)
            await _send(cdp.network.set_user_agent_override(user_agent=user_agent, user_agent_metadata=metadata))
            debug.log("[HEADLESS] Client Hints restored with native metadata")
            return True
        debug.log("[HEADLESS] Native Client Hints unavailable, falling back to UA-only override")
    except Exception as exc:
        debug.log(f"[HEADLESS] Client Hints restore failed: {exc}")
    # Fallback = zendriver's original behavior: never leave "HeadlessChrome" in the UA
    ua = info["ua"] if isinstance(info, dict) and info.get("ua") else fallback_ua
    try:
        await _send(cdp.network.set_user_agent_override(user_agent=ua.replace("Headless", "")))
    except Exception as exc:
        debug.log(f"[HEADLESS] UA-only fallback failed, UA may still read HeadlessChrome: {exc}")
    return False


async def _native_user_agent(tab, send):
    """The browser's UA string, read without touching this tab's override.
    Browser.getVersion reports the browser default; navigator.userAgent (the
    zendriver-patched UA) is the fallback. Either works once "Headless" is cut."""
    try:
        version = await send(cdp.browser.get_version())
        if isinstance(version, tuple) and len(version) > 3 and version[3]:
            return version[3]
    except Exception:
        pass
    try:
        ua = await asyncio.wait_for(asyncio.shield(
            tab.evaluate("navigator.userAgent", return_by_value=True)), 10)
    except Exception:
        return None
    return ua if isinstance(ua, str) and ua else None


async def _read_native_client_hints(tab):
    """userAgentData exists only in secure contexts; the startup about:blank is not
    one, so read it from the local chrome://version page (no network request)."""
    async def _eval():
        return await asyncio.wait_for(asyncio.shield(tab.evaluate(
            _NATIVE_CLIENT_HINTS_JS, await_promise=True, return_by_value=True)), 10)

    info = await _eval()
    if not isinstance(info, dict):
        await asyncio.wait_for(asyncio.shield(tab.get("chrome://version/")), 15)
        info = await _eval()
    return info


# ===== Shared captcha image capture =====

# Captcha <img> src markers: kham / ibon serve /pic.aspx?TYPE=, the UTK RWD
# sites (中職售票) /Home/pic?TYPE=, also under a virtual directory (/DEA/Home/pic).
CONST_CAPTCHA_IMG_SRC_MARKERS = ('/pic.aspx?TYPE=', '/Home/pic?TYPE=')
# The UTK RWD login popup's captcha shares the page with the order captcha and
# comes first in the DOM; it is never the one to solve here.
CONST_CAPTCHA_IMG_SKIP_IDS = ('master_chk_pic',)


async def nodriver_get_captcha_image_from_dom_snapshot(tab, config_dict):
    """
    Use DOMSnapshot to find captcha image inside Shadow DOM and get base64 data.
    Supports IMG elements whose src carries a CONST_CAPTCHA_IMG_SRC_MARKERS
    pattern, and a CANVAS fallback.
    Used by ibon and kham family platforms.
    Returns: img_base64 (bytes) or None
    """
    debug = util.create_debug_logger(config_dict)

    # Wait for page to stabilize before capturing
    import random
    await asyncio.sleep(random.uniform(0.5, 0.8))

    img_base64 = None

    try:
        # Get DOMSnapshot with Shadow DOM content
        documents, strings = await tab.send(cdp.dom_snapshot.capture_snapshot(
            computed_styles=[],
            include_dom_rects=True,
            include_paint_order=False
        ))

        # Find IMG element with captcha - get both URL and backend_node_id in one pass
        target_img_url = None
        img_backend_node_id = None

        for doc in documents:
            node_names = [strings[i] for i in doc.nodes.node_name]

            for idx, node_name in enumerate(node_names):
                if node_name.lower() == 'img':
                    if doc.nodes.attributes and idx < len(doc.nodes.attributes):
                        attrs = doc.nodes.attributes[idx]
                        attr_dict = {}
                        for i in range(0, len(attrs), 2):
                            if i + 1 < len(attrs):
                                attr_name = strings[attrs[i]]
                                attr_value = strings[attrs[i + 1]]
                                attr_dict[attr_name] = attr_value

                        src = attr_dict.get('src', '')
                        if attr_dict.get('id') in CONST_CAPTCHA_IMG_SKIP_IDS:
                            continue
                        if any(marker in src for marker in CONST_CAPTCHA_IMG_SRC_MARKERS):
                            target_img_url = src
                            if hasattr(doc.nodes, 'backend_node_id') and idx < len(doc.nodes.backend_node_id):
                                img_backend_node_id = doc.nodes.backend_node_id[idx]

                            debug.log(f"[CAPTCHA] Found IMG: {target_img_url}")
                            break

            if img_backend_node_id:
                break

        if not img_backend_node_id:
            # Try finding CANVAS element (new EventBuy format)
            debug.log("[CAPTCHA] IMG not found, searching for CANVAS element...")

            for doc in documents:
                node_names = [strings[i] for i in doc.nodes.node_name]

                for idx, node_name in enumerate(node_names):
                    if node_name.lower() == 'canvas':
                        # Found CANVAS element, use it for captcha
                        if hasattr(doc.nodes, 'backend_node_id') and idx < len(doc.nodes.backend_node_id):
                            img_backend_node_id = doc.nodes.backend_node_id[idx]

                            debug.log(f"[CAPTCHA] Found CANVAS element")
                            break

                if img_backend_node_id:
                    break

        if not img_backend_node_id:
            debug.log("[CAPTCHA] Neither IMG nor CANVAS found")
            return None

        # Make URL absolute if needed
        if target_img_url and target_img_url.startswith('/'):
            current_url = tab.target.url
            domain = '/'.join(current_url.split('/')[:3])
            target_img_url = domain + target_img_url

        # Use CDP DOM API to get IMG element position and screenshot
        try:

            if img_backend_node_id:
                # Initialize DOM document first (required after page reload)
                try:
                    await tab.send(cdp.dom.get_document())
                except:
                    pass  # Document may already be initialized

                # Convert backend_node_id to node_id using DOM.pushNodesByBackendIdsToFrontend
                try:
                    result = await tab.send(cdp.dom.push_nodes_by_backend_ids_to_frontend([img_backend_node_id]))
                    if result and len(result) > 0:
                        img_node_id = result[0]

                        # Scroll element into view first to ensure it's rendered
                        try:
                            await tab.send(cdp.dom.scroll_into_view_if_needed(node_id=img_node_id))
                            await asyncio.sleep(0.1)
                        except:
                            pass  # Element may already be visible

                        # Get box model for the IMG element
                        box_model = await tab.send(cdp.dom.get_box_model(node_id=img_node_id))

                        if box_model and hasattr(box_model, 'content'):
                            # content quad: [x1,y1, x2,y2, x3,y3, x4,y4]
                            quad = box_model.content
                            x = min(quad[0], quad[2], quad[4], quad[6])
                            y = min(quad[1], quad[3], quad[5], quad[7])
                            width = max(quad[0], quad[2], quad[4], quad[6]) - x
                            height = max(quad[1], quad[3], quad[5], quad[7]) - y

                            # Get device pixel ratio
                            device_pixel_ratio = await tab.evaluate('window.devicePixelRatio')

                            # WORKAROUND: Full page screenshot + PIL crop
                            # Region screenshot doesn't work with closed Shadow DOM
                            full_screenshot = await tab.send(cdp.page.capture_screenshot(format_='png'))

                            if full_screenshot:
                                import base64
                                from PIL import Image
                                import io

                                # Decode full screenshot
                                full_img_bytes = base64.b64decode(full_screenshot)
                                full_img = Image.open(io.BytesIO(full_img_bytes))

                                # Crop using PIL (coordinates need to account for device pixel ratio)
                                left = int(x * device_pixel_ratio)
                                top = int(y * device_pixel_ratio)
                                right = int((x + width) * device_pixel_ratio)
                                bottom = int((y + height) * device_pixel_ratio)

                                cropped_img = full_img.crop((left, top, right, bottom))

                                # Convert back to bytes
                                img_buffer = io.BytesIO()
                                cropped_img.save(img_buffer, format='PNG')
                                img_base64 = img_buffer.getvalue()

                                debug.log(f"[CAPTCHA] Screenshot: {len(img_base64)} bytes")

                        else:
                            debug.log("[CAPTCHA] Failed to get box model")
                    else:
                        debug.log("[CAPTCHA] Failed to convert backend_node_id")
                except Exception as dom_exc:
                    debug.log(f"[CAPTCHA] DOM API error: {dom_exc}")
            else:
                debug.log("[CAPTCHA] No backend_node_id found for IMG")

        except Exception as exc:
            if debug.enabled:
                debug.log(f"[CAPTCHA] Screenshot failed: {exc}")
                import traceback
                traceback.print_exc()

    except Exception as exc:
        if debug.enabled:
            debug.log(f"[CAPTCHA ERROR] Exception: {exc}")
            import traceback
            traceback.print_exc()

    return img_base64
