#!/usr/bin/env python3
#encoding=utf-8
import argparse
import base64
import json
import logging
import asyncio
import os
import pathlib
import platform
import random
import re
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime

# 強制使用 UTF-8 編碼輸出（解決 Windows CP950 編碼問題）
# 適用於所有輸出環境（終端、IDE、重定向、管道）
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace', line_buffering=True)
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace', line_buffering=True)

import zendriver as uc
from zendriver import cdp
import urllib.parse

import util
import settings
from NonBrowser import NonBrowser

try:
    import ocr_engine
except Exception as exc:
    print(exc)
    pass

from nodriver_common import *
from platforms.facebook import *
from platforms.fansigo import *
from platforms.cityline import *
from platforms.famiticket import *
from platforms.ticketplus import *
from platforms.funone import *
from platforms.kktix import *
from platforms.tixcraft import *
from platforms.ibon import *
from platforms.kham import *
from platforms.hkticketing import *

CONST_CITYLINE_SIGN_IN_URL = "https://www.cityline.com/Login.html?targetUrl=https%3A%2F%2Fwww.cityline.com%2FEvents.html"
CONST_CITYLINE_HK_SIGN_IN_URL = "https://www.cityline.com.hk/Login.html?targetUrl=%s"
CONST_FAMI_SIGN_IN_URL = "https://www.famiticket.com.tw/Home/User/SignIn"
CONST_HKTICKETING_SIGN_IN_URL = "https://premier.hkticketing.com/Secure/ShowLogin.aspx"
CONST_HKTICKETING_TYPE02_SIGN_IN_URL = "https://hkt.hkticketing.com/hant/#/login"
CONST_KHAM_SIGN_IN_URL = "https://kham.com.tw/application/UTK13/UTK1306_.aspx"
CONST_KKTIX_SIGN_IN_URL = "https://kktix.com/users/sign_in?back_to=%s"
CONST_TICKET_SIGN_IN_URL = "https://ticket.com.tw/application/utk13/utk1306_.aspx"
CONST_UDN_SIGN_IN_URL = "https://tickets.udnfunlife.com/application/UTK01/UTK0101_.aspx"
CONST_URBTIX_SIGN_IN_URL = "https://www.urbtix.hk/member-login"

logging.basicConfig()
logger = logging.getLogger('logger')


async def nodriver_goto_homepage(driver, config_dict):
    debug = util.create_debug_logger(config_dict)
    tab = None
    homepage = config_dict["homepage"]
    if util.is_site_url(homepage, 'kktix.com', 'kktix.cc'):
        # for like human.
        try:
            tab = await driver.get(homepage)
            await asyncio.sleep(random.uniform(1.0, 2.5))
        except Exception as e:
            print(f"[ERROR] Failed to navigate to kktix homepage: {e}")

        # Shared with nodriver_kktix_signin and the guest redirect so all three
        # agree on what counts as "configured" (issue #374).
        if is_kktix_account_configured(config_dict):
            if not is_kktix_login_page(homepage):
                homepage = CONST_KKTIX_SIGN_IN_URL % (homepage)

    if util.is_site_url(homepage, 'famiticket.com.tw', 'famiticket.com'):
        if len(config_dict["accounts"]["fami_account"])>0:
            homepage = CONST_FAMI_SIGN_IN_URL

    if util.is_site_url(homepage, 'kham.com.tw'):
        if len(config_dict["accounts"]["kham_account"])>0:
            homepage = CONST_KHAM_SIGN_IN_URL

    if is_ticket_com_tw_url(homepage):
        if len(config_dict["accounts"]["ticket_account"])>0:
            homepage = CONST_TICKET_SIGN_IN_URL

    if util.is_site_url(homepage, 'udnfunlife.com'):
        if len(config_dict["accounts"]["udn_account"])>0:
            homepage = CONST_UDN_SIGN_IN_URL

    if util.is_site_url(homepage, 'urbtix.hk'):
        if len(config_dict["accounts"]["urbtix_account"])>0:
            homepage = CONST_URBTIX_SIGN_IN_URL

    if util.is_site_url(homepage, 'cityline.com', 'cityline.com.hk'):
        if len(config_dict["accounts"]["cityline_account"])>0:
            if util.is_site_url(homepage, 'cityline.com.hk'):
                # HK events (shows.cityline.com.hk) live on the .com.hk realm and their
                # venue (venue.cityline.com.hk) only honours a .com.hk session. Logging in
                # on the global .com site would force a second login at the venue, so sign
                # in directly on .com.hk and return to the original event page.
                homepage = CONST_CITYLINE_HK_SIGN_IN_URL % urllib.parse.quote(config_dict["homepage"], safe='')
            else:
                homepage = CONST_CITYLINE_SIGN_IN_URL

    if util.is_site_url(homepage, 'hkticketing.com'):
        if len(config_dict["accounts"]["hkticketing_account"])>0:
            if util.is_site_url(homepage, 'hkt.hkticketing.com'):
                # Type02: hkt.hkticketing.com SPA
                homepage = CONST_HKTICKETING_TYPE02_SIGN_IN_URL
            else:
                # Type01: premier.hkticketing.com
                homepage = CONST_HKTICKETING_SIGN_IN_URL

    # https://ticketplus.com.tw/*
    if util.is_site_url(homepage, 'ticketplus.com.tw'):
        if is_ticketplus_account_configured(config_dict):
            homepage = "https://ticketplus.com.tw/"

    try:
        tab = await driver.get(homepage)
        await asyncio.sleep(random.uniform(1.0, 2.5))
    except Exception as e:
        print(f"[ERROR] Failed to navigate to homepage: {e}")

    tixcraft_family = False
    if util.is_site_url(homepage, 'tixcraft.com'):
        tixcraft_family = True

    if util.is_site_url(homepage, 'indievox.com'):
        tixcraft_family = True

    if util.is_ticketmaster_url(homepage):
        tixcraft_family = True

    if tixcraft_family:
        # Determine correct cookie domain and name based on homepage
        # Each site uses different session cookie names (Issue #207)
        if util.is_site_url(homepage, 'ticketmaster.sg'):
            cookie_domain = "ticketmaster.sg"
            cookie_name = "TIXPUISID"
        elif util.is_site_url(homepage, 'ticketmaster.ph'):
            # Same TixCraft engine and session cookie as SG (Issue #337)
            cookie_domain = "ticketmaster.ph"
            cookie_name = "TIXPUISID"
        elif util.is_site_url(homepage, 'ticketmaster.com'):
            cookie_domain = ".ticketmaster.com"
            cookie_name = "TIXUISID"
        elif util.is_site_url(homepage, 'indievox.com'):
            cookie_domain = "www.indievox.com"
            cookie_name = "IVUISID"
        else:
            cookie_domain = ".tixcraft.com"
            cookie_name = "TIXUISID"

        tixcraft_sid = config_dict["accounts"]["tixcraft_sid"]
        if len(tixcraft_sid) > 1:
            debug.log(f"[TIXCRAFT] Setting {cookie_name} cookie, length: {len(tixcraft_sid)}")

            try:
                # Step 1: Delete existing cookies (both legacy SID and session cookie)
                try:
                    await tab.send(cdp.network.delete_cookies(
                        name="SID",
                        domain=cookie_domain
                    ))
                    await tab.send(cdp.network.delete_cookies(
                        name=cookie_name,
                        domain=cookie_domain
                    ))
                    # Delete cookies from alternate domain to avoid conflicts
                    if util.is_site_url(homepage, 'indievox.com'):
                        await tab.send(cdp.network.delete_cookies(
                            name=cookie_name,
                            domain=".indievox.com"
                        ))
                    if util.is_site_url(homepage, 'ticketmaster.sg'):
                        await tab.send(cdp.network.delete_cookies(
                            name=cookie_name,
                            domain=".ticketmaster.sg"
                        ))
                    if util.is_site_url(homepage, 'ticketmaster.ph'):
                        await tab.send(cdp.network.delete_cookies(
                            name=cookie_name,
                            domain=".ticketmaster.ph"
                        ))
                    debug.log(f"[TIXCRAFT] Deleted existing SID and {cookie_name} cookies for domain: {cookie_domain}")
                except Exception as del_e:
                    debug.log(f"[TIXCRAFT] Note: Could not delete existing cookies: {del_e}")

                # Step 2: Set new session cookie using CDP
                cookie_result = await tab.send(cdp.network.set_cookie(
                    name=cookie_name,
                    value=tixcraft_sid,
                    domain=cookie_domain,
                    path="/",
                    secure=True,
                    http_only=True
                ))

                debug.log(f"[TIXCRAFT] CDP setCookie result: {cookie_result}")
                debug.log(f"[TIXCRAFT] {cookie_name} cookie set successfully")

                # Verify cookie was set
                updated_cookies = await driver.cookies.get_all()
                sid_cookies = [c for c in updated_cookies if c.name == cookie_name]
                if not sid_cookies:
                    debug.log(f"[TIXCRAFT] Warning: {cookie_name} cookie not found after setting")
                else:
                    debug.log(f"[TIXCRAFT] Verified {cookie_name} cookie: domain={sid_cookies[0].domain}, value length={len(sid_cookies[0].value)}")

            except Exception as e:
                debug.log(f"[TIXCRAFT] Error setting {cookie_name} cookie: {str(e)}")
                import traceback
                traceback.print_exc()
                debug.log("[TIXCRAFT] Falling back to old method...")

                # Fallback to old method if CDP fails
                cookies = await driver.cookies.get_all()
                # Filter out all existing SID and session cookies to avoid conflicts
                cookies_filtered = [c for c in cookies if c.name not in ('SID', cookie_name)]
                # Create new session cookie with correct attributes (Issue #144, #207)
                new_cookie = cdp.network.CookieParam(
                    cookie_name,
                    tixcraft_sid,
                    domain=cookie_domain,
                    path="/",
                    http_only=True,
                    secure=True
                )
                cookies_filtered.append(new_cookie)
                await driver.cookies.set_all(cookies_filtered)

                debug.log(f"[TIXCRAFT] {cookie_name} cookie set successfully (fallback method)")

    if util.is_site_url(homepage, 'ibon.com.tw'):
        # ibon fires a window.alert() on homepage load ("會員登入方式調整").
        # Register the global handler now so any future alert is auto-dismissed,
        # then clear the dialog that already opened during the driver.get() above
        # (whose JavascriptDialogOpening event has already passed and was missed).
        await register_ibon_alert_handler(tab, config_dict)
        await dismiss_pending_ibon_dialog(tab, config_dict)

        # Special handling for tour.ibon.com.tw:
        # Need to visit ticket.ibon.com.tw first to complete OAuth and get _at_e token
        is_tour_ibon = util.is_site_url(homepage, 'tour.ibon.com.tw')
        original_homepage = homepage

        if is_tour_ibon:
            debug.log("[TOUR IBON] Detected tour.ibon.com.tw homepage")
            debug.log("[TOUR IBON] Step 1: Visiting ticket.ibon.com.tw first for OAuth...")

            # Step 1: Visit ticket.ibon.com.tw homepage first
            try:
                tab = await driver.get("https://ticket.ibon.com.tw/")
                await asyncio.sleep(random.uniform(1.5, 2.5))
                # ticket.ibon homepage re-fires the same onload notice
                await dismiss_pending_ibon_dialog(tab, config_dict)
            except Exception as e:
                debug.log(f"[TOUR IBON] Error visiting ticket.ibon.com.tw: {e}")

        # Step 2: Set ibon cookie
        login_result = await nodriver_ibon_login(tab, config_dict, driver)

        if login_result['success']:
            debug.log("[IBON] login process completed successfully")
            # Reload so the server receives the cookie and establishes the session.
            # Without this, the first page load was anonymous; buying tickets would
            # trigger a login redirect even though the cookie is already set.
            if not is_tour_ibon:
                try:
                    await tab.reload()
                    await asyncio.sleep(random.uniform(1.0, 1.5))
                    await dismiss_pending_ibon_dialog(tab, config_dict)
                    debug.log("[IBON] Page reloaded to apply cookie session")
                except Exception as reload_exc:
                    debug.log(f"[IBON] Reload after cookie set failed: {reload_exc}")
        else:
            debug.log(f"[IBON] login process failed: {login_result.get('reason', 'unknown')}")
            if 'error' in login_result:
                debug.log(f"[IBON] Error details: {login_result['error']}")

        # Step 3: For tour.ibon.com.tw, navigate to original homepage after OAuth
        if is_tour_ibon:
            debug.log(f"[TOUR IBON] Step 2: Navigating to tour.ibon homepage: {original_homepage}")

            try:
                tab = await driver.get(original_homepage)
                await asyncio.sleep(random.uniform(1.5, 2.5))
                # Clear any onload dialog from tour.ibon homepage (no-op if none)
                await dismiss_pending_ibon_dialog(tab, config_dict)
            except Exception as e:
                debug.log(f"[TOUR IBON] Error navigating to tour.ibon homepage: {e}")

        # 不管成功與否，都繼續後續處理，讓使用者手動處理登入問題
        # 這樣可以避免完全中斷搶票流程

    # FunOne cookie injection (same pattern as TixCraft/iBon)
    if util.is_site_url(homepage, 'tickets.funone.io'):
        funone_cookie = config_dict["accounts"].get("funone_session_cookie", "").strip()
        if len(funone_cookie) > 1:
            debug.log(f"[FUNONE] Setting ticket_session cookie, length: {len(funone_cookie)}")

            try:
                # Set ticket_session cookie using CDP
                await tab.send(cdp.network.set_cookie(
                    name="ticket_session",
                    value=funone_cookie,
                    domain="tickets.funone.io",
                    path="/",
                    secure=False,
                    http_only=True
                ))

                debug.log("[FUNONE] ticket_session cookie set successfully")

                # Verify cookie was set
                updated_cookies = await driver.cookies.get_all()
                funone_cookies = [c for c in updated_cookies if c.name == 'ticket_session']
                if funone_cookies:
                    debug.log(f"[FUNONE] Verified cookie: domain={funone_cookies[0].domain}, value length={len(funone_cookies[0].value)}")

                    # Reload page to apply cookie
                    debug.log("[FUNONE] Reloading page to apply cookie...")
                    await tab.reload()
                    await asyncio.sleep(1.5)
                else:
                    debug.log("[FUNONE] Warning: ticket_session cookie not found after setting")

            except Exception as e:
                debug.log(f"[FUNONE] Error setting cookie: {str(e)}")

    return tab

async def nodrver_block_urls(tab, config_dict):
    """
    Block unnecessary network requests for performance and privacy

    Strategy for Cityline:
    - Allow: others.min.js (required for buy button and _global_citylineWebBase)
    - Block: Analytics/tracking requests initiated by others.min.js

    Strategy for TicketPlus:
    - Allow: Clarity beacons only, so the server sees normal user behavior
    - Blocking *.clarity.ms/* causes server-side detection (honeypot fake sessionId);
      verified 2026-04-01 (commit 1c7d1547). GA/GTM stay blocked and do NOT trigger it.
    """
    # Determine target platform from homepage URL
    homepage = config_dict.get("homepage", "")
    is_ticketplus = util.is_site_url(homepage, 'ticketplus.com.tw')

    NETWORK_BLOCKED_URLS = [
        # General tracking and analytics
        # Note: for TicketPlus, only clarity.ms (+ hotjar) is excluded below to avoid
        # server-side bot detection via missing beacons. GA/GTM remain blocked (not required).
        '*.appier.net/*',
        '*.c.appier.net/*',
        # Appier-owned QGraph/AIQUA marketing automation (push, in-web campaigns, behavior tracking)
        # quantumgraph.com / qgr.ph = QGraph (acquired by Appier 2018, renamed AIQUA); aiqua.io = AIQUA web SDK
        '*api.quantumgraph.com/*',
        '*cdn.qgr.ph/*',
        '*.aiqua.io/*',
        # ibon self-hosted DMP SDK. Uploads mem_id + sha256(email) + UA via
        # sendBeacon/fetch/XHR once loaded. The 2026-07-29 audit blocked the UAT
        # host preemptively while the SDK was dead (hardcoded UAT URL, 403).
        # Audit 2026-08-23: the inline loader now points at the production host
        # and the SDK really runs, so the UAT-only rule matched nothing. The UAT
        # pattern stays because the collector is still order-uat.../dmp.
        # Block the SDK PATH ONLY -- tour.ibon.com.tw also serves activity images
        # and the /event/{id} purchase flow handled in platforms/ibon.py, so a
        # domain-wide pattern would break ticket buying.
        # A/B verified 2026-08-23: window.IbonDMP falls back to the inline stub,
        # calls queue instead of throwing, no /dmp/api/v1.0/events request is
        # sent, and images / Guard API / Queue-it are unaffected.
        '*tour.ibon.com.tw/static/assets/javascripts/ibon-dmp.js*',
        '*tour-uat.ibon.com.tw/*',
        '*.cloudfront.com/*',
        '*.doubleclick.net/*',  # Covers securepubads.g.doubleclick.net
        '*.lndata.com/*',
        '*.rollbar.com/*',
        '*.smartlook.com/*',
        '*anymind360.com/*',  # Block Anymind360 tracking (loaded by cityline others.min.js)
        '*cdn.cookielaw.org/*',
        '*e2elog.fetnet.net*',
        '*fundingchoicesmessages.google.com/*',

        # Facebook Pixel tracking (does not affect FB login)
        '*connect.facebook.net/*/fbevents.js',
        '*connect.facebook.net/signals/*',

        # Google tracking (broad patterns cover specific URLs)
        '*google-analytics.*',  # Covers www.google-analytics.com/analytics.js & collect
        '*googlesyndication.*',  # Covers pagead2.googlesyndication.com
        '*googletagmanager.*',  # Covers www.googletagmanager.com/gtag/js
        '*googletagservices.*',
        '*googleadservices.com/*',  # Ad conversion tracking
        '*adtrafficquality.google/*',  # Ad quality detection

        # GA4
        '*analytics.google.com/*',

        # Social media and video
        '*.twitter.com/i/*',
        '*platform.twitter.com/*',
        '*syndication.twitter.com/*',
        '*youtube.com/*',
        '*player.youku.*',
        '*play.google.com/*',

        # Ad scripts
        '*/adblock.js',
        '*/google_ad_block.js',
        '*img.uniicreative.com/*',

        # Cityline: Allow others.min.js (required for buy button), block tracking only
        # '*cityline.com/js/others.min.js',  # DISABLED: Required for buy button rendering

        # Ticketmaster ad scripts
        '*ticketmaster.sg/js/adblock*',
        '*ticketmaster.sg/js/ads.js*',
        '*ticketmaster.ph/js/ads.js*',
        #'*ticketmaster.sg/epsf/asset/eps.js*',
        #'*ticketmaster.sg/epsf/asset/eps-gec.js',
        #'*ticketmaster.sg/epsf/asset/eps-mgr',
        '*ticketmaster.com/js/ads.js*',
        '*ticketmaster.com/epsf/asset/eps.js*',

        # Cloudflare analytics (KKTIX)
        '*static.cloudflareinsights.com/*',

        # Chat widgets (not needed for ticket purchase)
        '*chat.botbonnie.com/*',
        '*asset.botbonnie.com/*',
        '*web-chat-service.project.imbee.io/*',
        '*web-chat-assets.imbee.io/*',

        # Cookie consent geolocation
        '*geolocation.onetrust.com/*',

        # Ketch consent manager (TixCraft family, replaced OneTrust)
        '*ketchcdn.com/*',
        '*ketchjs.com/*',

        # Ad / behavior trackers on the legacy ASP.NET sites (KHAM, Ticket.com,
        # UDN) -- audit 2026-08-23. A/B verified: ticket links, buttons, body
        # text and console error count are identical with these blocked.
        # Dcard AdKit uploads a device fingerprint (?fingerprint=...) on KHAM+UDN
        '*pixel.dcard.tw/*',
        '*assets.dcard.tw/*',
        '*.taboola.com/*',
        '*.popin.cc/*',
        '*rixbeedesk.com/*',
        '*analytics.tiktok.com/*',
        '*tiktokw.us/*',
        '*ib.adnxs.com/*',
        '*tag.flvcdn.net/*',  # Meta CAPI Gateway loader

        # AviviD / Likr (Ticket.com): behavior tracking + push marketing
        '*.likr.tw/*',
        '*.likr.com.tw/*',
        '*advividnetwork.com/*',
        '*t.ssp.hinet.net/*',

        # Microsoft UET + Comscore (UDN)
        '*bat.bing.com/*',
        '*sb.scorecardresearch.com/*',

        # LINE Tag (KHAM / Ticket.com / UDN). Does not affect LINE login,
        # which goes through access.line.me.
        '*d.line-scdn.net/*',
        '*tr.line.me/*',

        # UDN customer-service chatbot (same policy as botbonnie / imbee)
        '*ccbot-front-ticket.a-p-i.io/*',
        '*ccbot-testfront.udn-device-dept.net/*',
    ]

    # Block session-recording trackers for non-TicketPlus platforms only.
    # These tools (Clarity, Hotjar) record mouse trails / clicks / scroll heatmaps,
    # which can fingerprint automated cursor behavior. TicketPlus is excluded because
    # its server-side detection requires real Clarity beacons (blocking yields honeypot data).
    # KKTIX loads both Clarity and Hotjar (see anti-detection-audit T8).
    if not is_ticketplus:
        NETWORK_BLOCKED_URLS.append('*.clarity.ms/*')
        NETWORK_BLOCKED_URLS.append('*.hotjar.com/*')
        NETWORK_BLOCKED_URLS.append('*.hotjar.io/*')

    if config_dict["advanced"]["hide_some_image"]:
        NETWORK_BLOCKED_URLS.append('*.woff')
        NETWORK_BLOCKED_URLS.append('*.woff2')
        NETWORK_BLOCKED_URLS.append('*.ttf')
        NETWORK_BLOCKED_URLS.append('*.otf')
        NETWORK_BLOCKED_URLS.append('*fonts.googleapis.com/earlyaccess/*')
        NETWORK_BLOCKED_URLS.append('*/ajax/libs/font-awesome/*')
        NETWORK_BLOCKED_URLS.append('*.ico')
        NETWORK_BLOCKED_URLS.append('*ticketimg2.azureedge.net/image/ActivityImage/*')
        NETWORK_BLOCKED_URLS.append('*static.tixcraft.com/images/activity/*')
        NETWORK_BLOCKED_URLS.append('*static.ticketmaster.sg/images/activity/*')
        NETWORK_BLOCKED_URLS.append('*static.ticketmaster.ph/images/activity/*')
        NETWORK_BLOCKED_URLS.append('*static.ticketmaster.com/images/activity/*')
        NETWORK_BLOCKED_URLS.append('*ticketimg2.azureedge.net/image/ActivityImage/ActivityImage_*')
        NETWORK_BLOCKED_URLS.append('*.azureedge.net/QWARE_TICKET//images/*')
        # Removed: '*static.ticketplus.com.tw/event/*' was blocking Vue JS/API resources needed for SPA rendering

        #NETWORK_BLOCKED_URLS.append('https://kktix.cc/change_locale?locale=*')
        NETWORK_BLOCKED_URLS.append('https://t.kfs.io/assets/logo_*.png')
        NETWORK_BLOCKED_URLS.append('https://t.kfs.io/assets/icon-*.png')
        NETWORK_BLOCKED_URLS.append('https://t.kfs.io/upload_images/*.jpg')

    if config_dict["advanced"]["block_facebook_network"]:
        NETWORK_BLOCKED_URLS.append('*facebook.com/*')
        NETWORK_BLOCKED_URLS.append('*.fbcdn.net/*')

    try:
        await tab.send(cdp.network.enable())
        # Block unnecessary network requests for performance optimization
        await tab.send(cdp.network.set_blocked_ur_ls(urls=NETWORK_BLOCKED_URLS))
    except Exception as exc:
        print(f"Warning: Failed to enable network blocking: {exc}")
        # Continue without network blocking if it fails

    # TicketPlus: clarity.ms is unblocked above; stub injection no longer needed
    # if is_ticketplus:
    #     await _inject_clarity_stub_for_ticketplus(tab)

    return tab


async def _inject_clarity_stub_for_ticketplus(tab):
    """
    Simulate Microsoft Clarity presence for TicketPlus without loading the real script.
    Injects a window.clarity queue stub so the Clarity tag script proceeds normally.
    Do NOT set .v or .t: tag script checks 'if (clarity.v || clarity.t) return early',
    so setting .v would prevent clarity.js from loading and no beacon would be sent.
    """
    # window.clarity stub: queue function only, lets tag script load clarity.js and send beacons
    clarity_stub_js = """(function() {
        if (typeof window.clarity === 'undefined') {
            var _cq = [];
            window.clarity = function() { _cq.push(arguments); };
            window.clarity.q = _cq;
        }
    })();"""
    try:
        await tab.send(cdp.page.add_script_to_evaluate_on_new_document(source=clarity_stub_js))
    except Exception as exc:
        print(f"[TicketPlus] Warning: Failed to inject Clarity stub: {exc}")



def parse_refresh_datetime(target_str):
    # Parse refresh_datetime setting to a datetime object.
    # Supports: "YYYY/MM/DD HH:MM:SS" | "HH:MM:SS" (today) | "" (disabled)
    # Returns: datetime or None
    if not target_str or not target_str.strip():
        return None
    target_str = target_str.strip()
    try:
        if '/' in target_str:
            return datetime.strptime(target_str, '%Y/%m/%d %H:%M:%S')
        else:
            # Stage 0: legacy HH:MM:SS format, treat as today
            today = datetime.now().date()
            t = datetime.strptime(target_str, '%H:%M:%S').time()
            return datetime.combine(today, t)
    except ValueError:
        return None


async def check_refresh_datetime_gate(tab, config_dict, state):
    # Gate platform dispatching until refresh_datetime is reached.
    # Returns True if gate is active (caller should continue),
    # False if gate is cleared (proceed with dispatching).
    current_str = config_dict.get("refresh_datetime", "")

    # Detect config change: reset state if user changed the value
    if current_str != state["target_str"]:
        state["target_str"] = current_str
        state["reached"] = False
        state["last_countdown_print"] = 0

    # If already reached, no gating
    if state["reached"]:
        return False

    target_dt = parse_refresh_datetime(current_str)
    if target_dt is None:
        # Empty or invalid = no waiting
        state["reached"] = True
        return False

    now = datetime.now()

    # Already past target time (covers "bot starts after target" case)
    if now >= target_dt:
        state["reached"] = True
        try:
            await tab.reload()
            print("[REFRESH] Target time reached, starting:", target_dt.strftime('%Y/%m/%d %H:%M:%S'))
        except Exception:
            pass
        return False

    # Before target time: gate is active
    remaining = (target_dt - now).total_seconds()

    # Countdown display
    now_mono = time.time()
    should_print = False
    if remaining <= 60:
        if now_mono - state["last_countdown_print"] >= 1.0:
            should_print = True
    else:
        if now_mono - state["last_countdown_print"] >= 10.0:
            should_print = True

    if should_print:
        if remaining > 3600:
            hrs = int(remaining // 3600)
            mins = int((remaining % 3600) // 60)
            print(f"[WAIT] Target: {current_str} | Remaining: {hrs}h {mins}m")
        elif remaining > 60:
            mins = int(remaining // 60)
            secs = int(remaining % 60)
            print(f"[WAIT] Target: {current_str} | Remaining: {mins}m {secs}s")
        else:
            print(f"[WAIT] Target: {current_str} | Remaining: {remaining:.1f}s")
        state["last_countdown_print"] = now_mono

    # Final 2-second approach: yield to event loop instead of busy-waiting
    # asyncio.sleep precision (~1ms on Windows) is sufficient; help text already
    # instructs users to set refresh_datetime 1-2 seconds before the target.
    if remaining <= 2.0:
        if remaining > 0:
            await asyncio.sleep(remaining)
        state["reached"] = True
        try:
            await tab.reload()
            print("[REFRESH] Target time reached, starting:", target_dt.strftime('%Y/%m/%d %H:%M:%S'))
        except Exception:
            pass
        return False

    return True

CONST_HEARTBEAT_INTERVAL_SEC = 5


async def heartbeat_writer(filepath, loop_state):
    # Runs as its own task beside the main loop, so a main loop stuck on a
    # CDP call no longer looks like a dead process (#431). The file carries
    # two signals: mtime = process alive, content = last main-loop tick.
    # settings.get_instance_status reads both.
    while True:
        try:
            with open(filepath, "w") as heartbeat_file:
                heartbeat_file.write(str(int(loop_state["last_tick"])))
        except Exception:
            pass
        await asyncio.sleep(CONST_HEARTBEAT_INTERVAL_SEC)


async def reload_config(config_dict, last_mtime, config_filepath):
    # Watch the config file this instance was actually launched with
    # (passing --input must not be overridden by edits to settings.json).
    if not os.path.exists(config_filepath):
        return config_dict, last_mtime

    try:
        current_mtime = os.path.getmtime(config_filepath)
        if current_mtime > last_mtime:
            await asyncio.sleep(0.1)
            with open(config_filepath, 'r', encoding='utf-8') as json_data:
                new_config = json.load(json_data)

                # Update fields
                fields = [
                    "ticket_number", "date_auto_select", "area_auto_select", "keyword_exclude",
                    "ocr_captcha", "tixcraft", "kktix", "cityline",
                    "refresh_datetime", "contact", "date_auto_fallback", "area_auto_fallback"
                ]
                for field in fields:
                    if field in new_config:
                        config_dict[field] = new_config[field]

                if "advanced" in new_config:
                    if "advanced" not in config_dict:
                        config_dict["advanced"] = {}
                    adv_fields = [
                        "play_sound", "disable_adjacent_seat", "hide_some_image",
                        "auto_guess_options", "user_guess_string", "auto_reload_page_interval",
                        "auto_reload_page_interval_range", "auto_reload_page_interval_max", "verbose",
                        "tixcraft_soft_block_delay",
                        "idle_keyword", "resume_keyword", "idle_keyword_second", "resume_keyword_second",
                        "discord_webhook_url", "telegram_bot_token", "telegram_chat_id",
                        "discount_code"
                    ]
                    for field in adv_fields:
                        if field in new_config["advanced"]:
                            config_dict["advanced"][field] = new_config["advanced"][field]
                    # The file did not go through settings.migrate_config here.
                    settings.normalize_reload_interval(config_dict["advanced"])

                print("Configuration reloaded from " + os.path.basename(config_filepath))
                return config_dict, current_mtime
    except Exception as e:
        print(f"[WARNING] Failed to reload config: {e}")

    return config_dict, last_mtime

def hide_url_values(text):
    """Replace the parameter values of every URL in text with ***.

    Order pages carry a member id in the URL, and users paste their log into
    bug reports. The parameter names stay, to tell the pages apart.
    """
    def hide(match):
        return match[1] + re.sub(r"=[^&#]*|(?<=[?&])[^=&#]+(?=[&#]|$)",
                                 lambda part: "=***" if part[0].startswith("=") else "***", match[2])

    return re.sub(r"(https?://[^\s?#'\"<>]+)([?#][^\s'\"<>]*)", hide, text)


async def main(args):
    # Derive instance id for multi-instance isolation:
    # --instance > --input filename stem > "default".
    # A config named settings.json always maps to "default" (legacy single-run).
    instance_id = ""
    if args and getattr(args, "instance", None):
        instance_id = args.instance
    elif args and getattr(args, "input", None):
        instance_id = os.path.splitext(os.path.basename(args.input))[0]
        if instance_id == "settings":
            instance_id = ""
    if instance_id:
        if util.set_instance_id(instance_id):
            print(f"[INSTANCE] Running as instance: {util.get_instance_id()}")
        else:
            print(f"[INSTANCE] Invalid instance id '{instance_id}' (allowed: [A-Za-z0-9_-], max 32 chars), fallback to default")

    config_dict = get_config_dict(args)

    # Global log prefix: override builtins.print to prepend an optional
    # [HH:MM:SS] timestamp and an always-on [instance] tag. Multi-instance runs
    # share one inherited stdout (-> one .temp/logs.txt), so the instance tag is
    # what makes each line attributable. Single chokepoint: every print() and
    # DebugLogger.log() flows through here.
    _show_timestamp = bool(config_dict and config_dict.get("advanced", {}).get("show_timestamp", False))
    _instance_tag = f"[{util.get_instance_id()}]"
    import builtins
    _original_print = builtins.print
    def _prefixed_print(*args_p, **kwargs_p):
        prefix_parts = []
        if _show_timestamp:
            prefix_parts.append(datetime.now().strftime("[%H:%M:%S]"))
        prefix_parts.append(_instance_tag)
        _original_print(*prefix_parts, *(hide_url_values(str(arg)) for arg in args_p), **kwargs_p)
    builtins.print = _prefixed_print

    driver = None
    tab = None
    if not config_dict is None:
        sandbox = False
        conf = get_extension_config(config_dict, args)
        nodriver_overwrite_prefs(conf)
        # PS: nodrirver run twice always cause error:
        # Failed to connect to browser
        # One of the causes could be when you are running as root.
        # In that case you need to pass no_sandbox=True
        install_change_tolerant_tab()
        #driver = await uc.start(conf, sandbox=sandbox, headless=config_dict["advanced"]["headless"])
        driver = await uc.start(conf)
        if not driver is None:
            # Output actual CDP port for MCP connection (when mcp_debug is requested)
            mcp_debug_requested = (args and hasattr(args, 'mcp_debug') and args.mcp_debug) or \
                                  config_dict["advanced"].get("mcp_debug_port", 0) > 0
            if mcp_debug_requested:
                actual_port = driver.config.port
                print(f"[MCP DEBUG] Browser started on actual port: {actual_port}")
                print(f"[MCP DEBUG] Update .mcp.json with: --browserUrl http://127.0.0.1:{actual_port}")
                # Write port to file for /mcpstart command auto-update
                # Non-default instances write into instances/<id>/ to avoid clobbering
                try:
                    if util.get_instance_id() == "default":
                        port_file = os.path.join(os.path.dirname(__file__), '..', '.temp', 'mcp_port.txt')
                        os.makedirs(os.path.dirname(port_file), exist_ok=True)
                    else:
                        port_file = util.get_instance_state_path('mcp_port.txt')
                    with open(port_file, 'w') as f:
                        f.write(str(actual_port))
                    print(f"[MCP DEBUG] Port saved to {port_file}")
                except Exception as e:
                    print(f"[MCP DEBUG] Warning: Could not save port to file: {e}")
            initial_tab = driver.main_tab
            if initial_tab:
                if config_dict["advanced"]["headless"]:
                    if not await nodriver_fix_headless_client_hints(driver, initial_tab, config_dict):
                        util.create_debug_logger(config_dict).log(
                            "[HEADLESS] Warning: native Client Hints not restored; "
                            "navigator.userAgentData may be empty (detectable)")
                await nodrver_block_urls(initial_tab, config_dict)
            tab = await nodriver_goto_homepage(driver, config_dict)
            if tab is None:
                print("[ERROR] Homepage navigation failed. Cannot continue.")
                sys.exit()
            if not initial_tab:
                tab = await nodrver_block_urls(tab, config_dict)
            if not config_dict["advanced"]["headless"]:
                await nodriver_resize_window(tab, config_dict)
        else:
            print("無法使用nodriver，程式無法繼續工作")
            sys.exit()
    else:
        print("Load config error!")
        sys.exit()

    url = ""
    last_url = ""
    cloudflare_checked = False
    cloudflare_fail_count = 0
    last_paused_state = False  # Track pause state changes

    ocr = None
    Captcha_Browser = None
    try:
        if config_dict["ocr_captcha"]["enable"]:
            ocr = create_ocr_for_platform(config_dict)
            if ocr is None:
                ocr = ocr_engine.CaptchaOcr(beta=config_dict["ocr_captcha"]["beta"])
                ocr.set_ranges(1)
            Captcha_Browser = NonBrowser()
            if len(config_dict["accounts"]["tixcraft_sid"]) > 1:
                #set_non_browser_cookies(driver, config_dict["homepage"], Captcha_Browser)
                pass
            warm_up_ocr(ocr)
    except Exception as exc:
        debug = util.create_debug_logger(config_dict)
        debug.log(f"[OCR INIT] Failed to initialize OCR: {exc}")

    maxbot_last_reset_time = time.time()
    # Phase 3: liveness heartbeat in instances/<id>/heartbeat.txt (default
    # instance writes to the app root). The main loop only stamps its tick;
    # heartbeat_writer does the file I/O on its own schedule.
    heartbeat_filename = settings.CONST_HEARTBEAT_FILE
    loop_state = {"last_tick": time.time()}
    heartbeat_task = asyncio.create_task(heartbeat_writer(
        util.get_instance_state_path(heartbeat_filename), loop_state))
    last_empty_url_log = 0.0  # [URL DIAG] Step 0: throttle empty-url diagnostics
    is_quit_bot = False
    refresh_datetime_state = {
        "target_str": "",
        "reached": False,
        "last_countdown_print": 0,
    }
    ticketplus_purchase_done = False  # Guard: stop polling after purchase completed

    # Initialize config mtime (hot-reload watches the file actually loaded)
    app_root = util.get_app_root()
    config_filepath = os.path.join(app_root, CONST_MAXBOT_CONFIG_FILE)
    if args and getattr(args, "input", None):
        config_filepath = args.input
    config_mtime = 0
    if os.path.exists(config_filepath):
        config_mtime = os.path.getmtime(config_filepath)

    while True:
        await asyncio.sleep(0.05)

        config_dict, config_mtime = await reload_config(config_dict, config_mtime, config_filepath)

        # Phase 3: mark main-loop progress for the dashboard's busy check.
        loop_state["last_tick"] = time.time()

        # pass if driver not loaded.
        if driver is None:
            print("nodriver not accessible!")
            break

        # Stop request: per-instance stop flag -> reuse the clean shutdown
        # path below (driver.stop + break). Checked before the CDP round-trip
        # so a stop is caught as early as possible.
        if not is_quit_bot and await check_and_handle_quit(config_dict):
            is_quit_bot = True

        if not is_quit_bot:
            url, is_quit_bot = await nodriver_current_url(tab, config_dict)
            #print("url:", url)

        if is_quit_bot:
            # Stop the writer first, or it recreates the heartbeat file removed below.
            heartbeat_task.cancel()
            try:
                await driver.stop()
                driver = None
            except Exception as e:
                pass
            # Remove this instance's stop + heartbeat files so the dashboard
            # shows offline on the next poll (no 30s heartbeat timeout wait).
            util.force_remove_file(util.get_instance_state_path(CONST_MAXBOT_INT28_QUIT_FILE))
            util.force_remove_file(util.get_instance_state_path(heartbeat_filename))
            break

        if url is None:
            continue
        else:
            if len(url) == 0:
                # [URL DIAG] Step 0: empty url makes the loop skip all dispatch
                # silently (this is the suspected on-sale-reload freeze point).
                # Throttle so a sustained empty-url stretch logs ~every 2s.
                now_mono = time.time()
                if now_mono - last_empty_url_log >= 2.0:
                    last_empty_url_log = now_mono
                    target_url_now = getattr(getattr(tab, 'target', None), 'url', None)
                    util.create_debug_logger(config_dict).log(
                        f"[URL DIAG] empty url, skipping dispatch; "
                        f"target.url={target_url_now!r}; "
                        f"silent_ws_errors={get_url_error_count()}; "
                        f"js_timeouts={get_url_js_timeout_count()}"
                    )
                continue

        is_maxbot_paused = await check_and_handle_pause(config_dict)

        # Detect pause state change and show message immediately
        # Label with instance id so mixed multi-instance logs stay readable
        if is_maxbot_paused and not last_paused_state:
            instance_suffix = "" if util.get_instance_id() == "default" else f" [{util.get_instance_id()}]"
            print("BOT Paused." + instance_suffix)
        last_paused_state = is_maxbot_paused

        if len(url) > 0 :
            if url != last_url:
                print(url)
                write_last_url_to_file(url)
                cloudflare_checked = False
                cloudflare_fail_count = 0
            last_url = url

        if is_maxbot_paused:
            if util.is_site_or_queue_url(url, 'kktix.com', 'kktix.cc'):
                await nodriver_kktix_paused_main(tab, url, config_dict)
            # sleep more when paused.
            await asyncio.sleep(0.1)
            continue

        # Gate: block platform dispatching until refresh_datetime target time
        if await check_refresh_datetime_gate(tab, config_dict, refresh_datetime_state):
            await asyncio.sleep(0.1)
            continue

        # Cloudflare challenge detection (only on URL change to avoid performance hit)
        # After 3 consecutive failures on same URL, stop retrying to avoid infinite loop
        # Skip the Cityline and KKTIX login pages: the Turnstile there is part of
        # the login form, not a page-wide block (covers cityline.com, the venue
        # cityline.com.hk pages, and kktix.com / kktix.cc sign-in).
        #
        # Handling it from here would fight the platform module, which is about
        # to drive the same form: the generic handler clicks the checkbox on its
        # own schedule and can consume the widget between the sign-in code
        # filling the credentials and submitting them. Ownership of a login-form
        # Turnstile therefore belongs to nodriver_kktix_signin and to
        # nodriver_cityline_login, which solve it as part of their own sequence.
        if is_cityline_login_page(url) or is_kktix_login_page(url):
            cloudflare_checked = True
        if not cloudflare_checked and cloudflare_fail_count < 3:
            is_cloudflare = await detect_cloudflare_challenge(tab, show_debug=config_dict.get("advanced", {}).get("verbose", False))
            cloudflare_checked = True
            if is_cloudflare:
                print("[CLOUDFLARE] Challenge page detected, attempting to solve...")
                cf_result = await handle_cloudflare_challenge(tab, config_dict)
                if cf_result:
                    cloudflare_checked = False  # Re-check after successful handling
                    cloudflare_fail_count = 0
                    continue
                else:
                    cloudflare_fail_count += 1
                    cloudflare_checked = False  # Allow retry on next loop iteration
                    if cloudflare_fail_count >= 3:
                        print("[CLOUDFLARE] Max failures reached, waiting for URL change to retry")

        # for kktix.cc and kktix.com
        if util.is_site_or_queue_url(url, 'kktix.com', 'kktix.cc'):
            is_quit_bot = await nodriver_kktix_main(tab, url, config_dict)
            if is_quit_bot:
                # 不自動暫停：讓多開實例可獨立運作
                # 保留 is_quit_bot = False 以防止程式結束，但不建立暫停檔案
                is_quit_bot = False

        tixcraft_family = False
        if util.is_site_or_queue_url(url, 'tixcraft.com'):
            tixcraft_family = True

        if util.is_site_or_queue_url(url, 'indievox.com'):
            tixcraft_family = True

        if util.is_ticketmaster_url(url) or util.is_site_or_queue_url(url, 'ticketmaster.'):
            tixcraft_family = True

        if tixcraft_family:
            is_quit_bot = await nodriver_tixcraft_main(tab, url, config_dict, ocr, Captcha_Browser)
            if is_quit_bot:
                # 不自動暫停：讓多開實例可獨立運作
                # 保留 is_quit_bot = False 以防止程式結束，但不建立暫停檔案
                is_quit_bot = False

        if util.is_site_or_queue_url(url, 'famiticket.com.tw', 'famiticket.com'):
            await nodriver_famiticket_main(tab, url, config_dict)

        if util.is_site_or_queue_url(url, 'ibon.com.tw'):
            await nodriver_ibon_main(tab, url, config_dict, ocr, Captcha_Browser)

        kham_family = False
        if util.is_site_or_queue_url(url, 'kham.com.tw'):
            kham_family = True

        if is_ticket_com_tw_url(url):
            kham_family = True

        if util.is_site_or_queue_url(url, 'tickets.udnfunlife.com'):
            kham_family = True

        # 中職售票 (中信兄弟 / 味全龍 / 富邦悍將, plus 中信特攻 / 富邦勇士 basketball): the RWD build of the same UTK system
        if is_utk_rwd_url(url):
            kham_family = True

        if kham_family:
            tab = await nodriver_kham_main(tab, url, config_dict, ocr)

        # https://ticketplus.com.tw/*
        # Stop after a purchase until the user opens an activity page again (#422).
        if ticketplus_purchase_done and util.is_site_or_queue_url(url, 'ticketplus.com.tw') and is_ticketplus_event_page(url):
            print("[TICKETPLUS] Activity page opened after purchase, resuming")
            ticketplus_purchase_done = False

        if util.is_site_or_queue_url(url, 'ticketplus.com.tw') and not ticketplus_purchase_done:
            tp_status = await nodriver_ticketplus_main(tab, url, config_dict, ocr, Captcha_Browser)

            if isinstance(tp_status, dict):
                if tp_status.get("purchase_completed", False):
                    if not ticketplus_purchase_done:
                        print("[SUCCESS] TicketPlus purchase completed")
                        ticketplus_purchase_done = True
                elif tp_status.get("is_ticket_assigned", False) and '/confirm/' in url.lower():
                    if not ticketplus_purchase_done:
                        print("[SUCCESS] TicketPlus on confirmation page, booking successful")
                        ticketplus_purchase_done = True

        if util.is_site_or_queue_url(url, 'urbtix.hk'):
            #urbtix_main(driver, url, config_dict)
            pass

        if util.is_site_or_queue_url(url, 'cityline.com', 'cityline.com.hk'):
            tab = await nodriver_cityline_main(tab, url, config_dict)

        softix_family = False
        if util.is_site_or_queue_url(url, 'hkticketing.com'):
            softix_family = True
        if util.is_site_or_queue_url(url, 'galaxymacau.com'):
            softix_family = True
        if util.is_site_or_queue_url(url, 'ticketek.com', 'ticketek.com.au'):
            softix_family = True
        if softix_family:
            tab = await nodriver_hkticketing_main(tab, url, config_dict)

        # FunOne Tickets
        if util.is_site_or_queue_url(url, 'tickets.funone.io'):
            tab = await nodriver_funone_main(tab, url, config_dict)

        # FANSI GO
        if util.is_site_or_queue_url(url, 'go.fansi.me'):
            tab = await nodriver_fansigo_main(tab, url, config_dict)

        # FANSI GO Cognito login
        if util.is_site_url(url, FANSIGO_COGNITO_DOMAIN):
            await nodriver_fansigo_signin(tab, url, config_dict)

        # for facebook
        facebook_login_url = 'https://www.facebook.com/login.php?'
        if url[:len(facebook_login_url)]==facebook_login_url:
            await nodriver_facebook_main(tab, config_dict)

def run_ocr_self_test():
    """Load every bundled OCR model and read one rendered image; 0 means OCR works.

    Run by build_scripts/build_local.py against the frozen binary: the
    ocr_engine import is wrapped in try/except, so a bundle with a broken
    onnxruntime or missing model files still passes --help. Uses print because
    the build script reads it.
    """
    try:
        import ocr_engine
        from io import BytesIO
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:
        print(f"OCR self-test FAILED: import error: {exc}")
        return 1

    # Captcha-sized glyphs: PIL's tiny default bitmap font is too small for
    # the universal model to read reliably.
    image = Image.new("RGB", (120, 40), color="white")
    ImageDraw.Draw(image).text((8, 4), "A1B2", fill="black",
                               font=ImageFont.load_default(size=28))
    buffer = BytesIO()
    image.save(buffer, format="PNG")

    models = [("universal", create_universal_ocr(settings.get_default_config()))]
    try:
        models.append(("builtin", ocr_engine.CaptchaOcr()))
        models.append(("builtin beta", ocr_engine.CaptchaOcr(beta=True)))
    except Exception as exc:
        print(f"OCR self-test FAILED: builtin model did not load: {exc}")
        return 1

    for name, ocr in models:
        if ocr is None:
            print(f"OCR self-test FAILED: {name} model did not load")
            return 1
        result = ocr.classification(buffer.getvalue())
        print(f"OCR self-test {name}: {result!r}")
        if not isinstance(result, str) or not result.strip():
            print(f"OCR self-test FAILED: {name} model returned no text")
            return 1

    print("OCR self-test passed")
    return 0


def cli():
    parser = argparse.ArgumentParser(
            description="MaxBot Aggument Parser")

    parser.add_argument("--input",
        help="config file path",
        type=str)

    parser.add_argument("--instance",
        help="instance name for multi-instance isolation (default: derived from --input filename)",
        type=str)

    parser.add_argument("--homepage",
        help="overwrite homepage setting",
        type=str)

    parser.add_argument("--ticket_number",
        help="overwrite ticket_number setting",
        type=int)

    #default="False",
    parser.add_argument("--headless",
        help="headless mode",
        type=str)

    parser.add_argument("--browser",
        help="overwrite browser setting",
        default='',
        choices=['chrome','firefox','edge','safari','brave'],
        type=str)

    parser.add_argument("--window_size",
        help="Window size",
        type=str)

    parser.add_argument("--proxy_server",
        help="overwrite proxy server, format: ip:port",
        type=str)

    parser.add_argument("--date_auto_select_mode",
        help="overwrite date_auto_select mode",
        choices=['random', 'center', 'from top to bottom', 'from bottom to top'],
        type=str)

    parser.add_argument("--date_keyword",
        help="overwrite date_auto_select date_keyword",
        type=str)

    parser.add_argument("--area_auto_select_mode",
        help="overwrite area_auto_select mode",
        choices=['random', 'center', 'from top to bottom', 'from bottom to top'],
        type=str)

    parser.add_argument("--area_keyword",
        help="overwrite area_auto_select area_keyword",
        type=str)

    parser.add_argument("--mcp_debug",
        help="Enable MCP debug mode with fixed CDP port (default: 9222)",
        nargs='?',
        const=9222,
        type=int)

    parser.add_argument("--mcp_connect",
        help="Connect to existing Chrome on specified port (e.g., --mcp_connect 9222)",
        type=int,
        metavar="PORT")

    # Build check only (see run_ocr_self_test), so it stays out of --help.
    parser.add_argument("--self-test",
        action="store_true",
        help=argparse.SUPPRESS)

    args = parser.parse_args()
    if args.self_test:
        sys.exit(run_ocr_self_test())
    asyncio.run(main(args))

if __name__ == "__main__":
    cli()
