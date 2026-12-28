import json
import os
import pathlib
import platform
import random
import re
import socket
import subprocess
import sys
import threading
from datetime import datetime
from typing import Optional

import requests
import urllib.parse
import uuid

CONST_FROM_TOP_TO_BOTTOM = "from top to bottom"
CONST_FROM_BOTTOM_TO_TOP = "from bottom to top"
CONST_CENTER = "center"
CONST_RANDOM = "random"

# Keyword delimiter constants (Issue #23)
CONST_KEYWORD_DELIMITER = ';'  # New delimiter (semicolon)

# Buffer size for the Windows short (8.3) path of a sound file.
CONST_WINDOWS_MAX_PATH = 260

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36"

def get_ip_address():
    gethostname = None
    try:
        gethostname = socket.gethostname()
    except Exception as exc:
        print("gethostname", exc)
        gethostname = None

    default_ip = "127.0.0.1"
    ip = default_ip

    check_public_ip = True    
    if "macos" in platform.platform().lower():
        if "arm64" in platform.platform().lower():
            check_public_ip = False

    if check_public_ip and not gethostname is None:
        try:
            ip = [l for l in ([ip for ip in socket.gethostbyname_ex(gethostname)[2]
                if not ip.startswith("127.")][:1], [[(s.connect(('8.8.8.8', 53)),
                s.getsockname()[0], s.close()) for s in [socket.socket(socket.AF_INET,
                socket.SOCK_DGRAM)]][0][1]]) if l][0][0]
        except Exception as exc:
            print("gethostbyname_ex", exc)
            ip = gethostname
    
    #print("get_ip_address:", ip)
    return ip

def is_connectable(port: int, host: Optional[str] = "localhost") -> bool:
    """Tries to connect to the server at port to see if it is running.

    :Args:
     - port - The port to connect.
    """
    socket_ = None
    _is_connectable_exceptions = (socket.error, ConnectionResetError)
    try:
        socket_ = socket.create_connection((host, port), 1)
        result = True
    except _is_connectable_exceptions:
        result = False
    finally:
        if socket_:
            socket_.close()
    return result

def remove_html_tags(text):
    ret = ""
    if not text is None:
        clean = re.compile('<.*?>')
        ret = re.sub(clean, '', text)
        ret = ret.strip()
    return ret

# common functions.
def find_between( s, first, last ):
    ret = ""
    try:
        start = s.index( first ) + len( first )
        end = s.index( last, start )
        ret = s[start:end]
    except ValueError:
        pass
    return ret

def is_arm():
    ret = False
    if "-arm" in platform.platform():
        ret = True
    return ret

def get_app_root():
    app_root = ""
    if hasattr(sys, 'frozen'):
        # Frozen executable (PyInstaller)
        basis = sys.executable
        app_root = os.path.dirname(basis)
    else:
        # Running from source - return the directory where this script is located
        # This ensures we always get the src/ directory regardless of cwd
        app_root = os.path.dirname(os.path.abspath(__file__))
    return app_root


# ===== Multi-instance support =====
# Each bot process owns an instance id (derived from its config filename).
# State files (pause flag, last URL, online answer) resolve through
# get_instance_state_path() so concurrent instances do not clobber each other.
# The "default" instance keeps legacy root paths for backward compatibility.

CONST_DEFAULT_INSTANCE_ID = "default"
_instance_id = CONST_DEFAULT_INSTANCE_ID

def set_instance_id(instance_id):
    global _instance_id
    if instance_id and re.match(r'^[A-Za-z0-9_-]{1,32}$', instance_id):
        _instance_id = instance_id
        return True
    return False

def get_instance_id():
    return _instance_id

def get_instance_state_path(filename):
    app_root = get_app_root()
    if _instance_id == CONST_DEFAULT_INSTANCE_ID:
        return os.path.join(app_root, filename)
    instance_dir = os.path.join(app_root, "instances", _instance_id)
    os.makedirs(instance_dir, exist_ok=True)
    return os.path.join(instance_dir, filename)


def format_keyword_for_display(keyword_string):
    """
    Format JSON keyword string for GUI display.

    JSON Input:  "AA BB","CC","DD"
    GUI Output:  AA BB;CC;DD

    This function removes quotes and converts comma delimiters to semicolons
    for user-friendly display (Issue #23).
    """
    if len(keyword_string) > 0:
        # Convert keyword delimiter from "," to ";" BEFORE removing quotes
        # This preserves commas within keywords (e.g., "3,280","2,680" → "3,280";"2,680")
        keyword_string = keyword_string.replace('","', '"' + CONST_KEYWORD_DELIMITER + '"')
        keyword_string = keyword_string.replace("','", "'" + CONST_KEYWORD_DELIMITER + "'")

        # Remove all quotes for display
        keyword_string = keyword_string.replace('"', '').replace("'", '')
    return keyword_string

def format_config_keyword_for_json(user_input):
    """
    Format user input keywords for JSON storage.

    User Input:  AA BB;CC;DD
    JSON Output: "AA BB","CC","DD"

    This function adds quotes to protect keywords with spaces.
    Use semicolon (;) as the only delimiter (Issue #23).
    Commas within keywords (e.g., "3,280") are preserved.
    """
    if len(user_input) > 0:
        # Remove any existing quotes first (for idempotency)
        user_input = user_input.replace('"', '').replace("'", '')

        # Handle JSON object format
        if user_input[:1]=="{" and user_input[-1:]=="}":
            tmp_json = {}
            try:
                tmp_json = json.loads(user_input)
                key=list(tmp_json.keys())[0]
                first_item=tmp_json[key]
                user_input = str(first_item)
            except Exception as exc:
                pass

        # Handle array format
        if user_input[:1]=="[" and user_input[-1:]=="]":
            user_input=user_input[1:]
            user_input=user_input[:-1]
            user_input = user_input.replace('"', '').replace("'", '')

        # Add quotes to each keyword
        # Use semicolon as the ONLY delimiter (Issue #23)
        if CONST_KEYWORD_DELIMITER in user_input:
            items = user_input.split(CONST_KEYWORD_DELIMITER)
            user_input = ','.join([f'"{item.strip()}"' for item in items if item.strip()])
        else:
            user_input = f'"{user_input.strip()}"'

    return user_input

def is_text_match_keyword(keyword_string, text, config_dict=None):
    """
    Check if text matches any keyword in keyword_string.

    Args:
        keyword_string: Keyword string, semicolon (;) delimited.
            Lists are not supported.
        text: Text to match
        config_dict: Optional config dictionary (reserved for future use)

    Returns:
        bool: True if text matches any keyword

    Delimiter: Only semicolon (;) is supported (Issue #23).
    Commas within keywords (e.g., "3,280") are preserved.
    Space-separated keywords use AND logic (e.g., "1280 一般" matches text containing both).
    """
    is_match_keyword = True
    if len(keyword_string) > 0 and len(text) > 0:

        # Handle semicolon-separated format (Issue #23)
        if CONST_KEYWORD_DELIMITER in keyword_string and not '"' in keyword_string:
            # Convert "3,280;2,680" to "3,280","2,680"
            items = keyword_string.split(CONST_KEYWORD_DELIMITER)
            keyword_string = ','.join([f'"{item.strip()}"' for item in items if item.strip()])

        # directly input text into arrray field.
        if len(keyword_string) > 0:
            if not '"' in keyword_string:
                keyword_string = '"' + keyword_string + '"'

        is_match_keyword = False
        keyword_array = []
        try:
            keyword_array = json.loads("["+ keyword_string +"]")
        except Exception as exc:
            keyword_array = []
        for item_list in keyword_array:
            if len(item_list) > 0:
                if ' ' in item_list:
                    keyword_item_array = item_list.split(' ')
                    is_match_all = True
                    for each_item in keyword_item_array:
                        if not each_item in text:
                            is_match_all = False
                    if is_match_all:
                        is_match_keyword = True
                else:
                    if item_list in text:
                        is_match_keyword = True
            else:
                is_match_keyword = True
            if is_match_keyword:
                break
    return is_match_keyword

def save_json(config_dict, target_path):
    json_str = json.dumps(config_dict, indent=4)
    try:
        with open(target_path, 'w') as outfile:
            outfile.write(json_str)
    except Exception as e:
        pass

def write_string_to_file(filename, data):
    outfile = None
    if platform.system() == 'Windows':
        outfile = open(filename, 'w', encoding='UTF-8')
    else:
        outfile = open(filename, 'w')

    if not outfile is None:
        outfile.write("%s" % data)


def play_mp3_async(sound_filename):
    threading.Thread(target=play_mp3, args=(sound_filename,)).start()

def _play_sound_windows(sound_filename):
    """Play a wav or mp3 through winmm MCI and wait until it ends."""
    from ctypes import create_unicode_buffer, windll
    send = windll.winmm.mciSendStringW
    alias = "th_sound_" + uuid.uuid4().hex
    error_code = send('open "%s" alias %s' % (sound_filename, alias), None, 0, 0)
    if error_code != 0:
        # MCI refuses long paths (about 128 characters and up); the 8.3 short
        # form of the same path usually fits.
        short_path = create_unicode_buffer(CONST_WINDOWS_MAX_PATH)
        if windll.kernel32.GetShortPathNameW(sound_filename, short_path, CONST_WINDOWS_MAX_PATH):
            error_code = send('open "%s" alias %s' % (short_path.value, alias), None, 0, 0)
    if error_code != 0:
        raise OSError("MCI open failed: %d" % error_code)
    try:
        error_code = send("play %s wait" % alias, None, 0, 0)
        if error_code != 0:
            raise OSError("MCI play failed: %d" % error_code)
    finally:
        send("close %s" % alias, None, 0, 0)

def play_mp3(sound_filename):
    """Play a wav or mp3 and wait for it to end; a failure stays silent."""
    system = platform.system()
    try:
        if system == 'Windows':
            _play_sound_windows(sound_filename)
        elif system == 'Darwin':
            # afplay ships with macOS and reads both wav and mp3.
            subprocess.run(["afplay", sound_filename], check=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:
        if system == 'Windows':
            import winsound
            try:
                winsound.PlaySound(sound_filename, winsound.SND_FILENAME)
            except Exception as exc2:
                pass


def force_remove_file(filepath):
    if os.path.exists(filepath):
        try:
            os.remove(filepath)
        except Exception as exc:
            pass


def t_or_f(arg):
    ret = False
    ua = str(arg).upper()
    if 'TRUE'.startswith(ua):
        ret = True
    elif 'YES'.startswith(ua):
        ret = True
    return ret

def format_keyword_string(keyword):
    """
    Minimal keyword formatting - no normalization.
    Input text is matched exactly as provided (Issue #23).
    Only removes full-width spaces that are clearly erroneous.
    """
    if not keyword is None:
        if len(keyword) > 0:
            keyword = keyword.replace('　','')  # Remove full-width space only
    return keyword

def format_quota_string(formated_html_text):
    formated_html_text = formated_html_text.replace('「','【')
    formated_html_text = formated_html_text.replace('『','【')
    formated_html_text = formated_html_text.replace('〔','【')
    formated_html_text = formated_html_text.replace('﹝','【')
    formated_html_text = formated_html_text.replace('〈','【')
    formated_html_text = formated_html_text.replace('《','【')
    formated_html_text = formated_html_text.replace('［','【')
    formated_html_text = formated_html_text.replace('〖','【')
    formated_html_text = formated_html_text.replace('[','【')
    formated_html_text = formated_html_text.replace('（','【')
    formated_html_text = formated_html_text.replace('(','【')

    formated_html_text = formated_html_text.replace('」','】')
    formated_html_text = formated_html_text.replace('』','】')
    formated_html_text = formated_html_text.replace('〕','】')
    formated_html_text = formated_html_text.replace('﹞','】')
    formated_html_text = formated_html_text.replace('〉','】')
    formated_html_text = formated_html_text.replace('》','】')
    formated_html_text = formated_html_text.replace('］','】')
    formated_html_text = formated_html_text.replace('〗','】')
    formated_html_text = formated_html_text.replace(']','】')
    formated_html_text = formated_html_text.replace('）','】')
    formated_html_text = formated_html_text.replace(')','】')
    return formated_html_text

def full2half(keyword):
    n = ""
    if not keyword is None:
        if len(keyword) > 0:
            for char in keyword:
                num = ord(char)
                if num == 0x3000:
                    num = 32
                elif 0xFF01 <= num <= 0xFF5E:
                    num -= 0xfee0
                n += chr(num)
    return n

def get_chinese_numeric():
    my_dict = {}
    my_dict['0']=['0','０','zero','零']
    my_dict['1']=['1','１','one','一','壹','①','❶','⑴']
    my_dict['2']=['2','２','two','二','貳','②','❷','⑵']
    my_dict['3']=['3','３','three','三','叁','③','❸','⑶']
    my_dict['4']=['4','４','four','四','肆','④','❹','⑷']
    my_dict['5']=['5','５','five','五','伍','⑤','❺','⑸']
    my_dict['6']=['6','６','six','六','陸','⑥','❻','⑹']
    my_dict['7']=['7','７','seven','七','柒','⑦','❼','⑺']
    my_dict['8']=['8','８','eight','八','捌','⑧','❽','⑻']
    my_dict['9']=['9','９','nine','九','玖','⑨','❾','⑼']
    return my_dict

# 同義字
def synonym_dict(char):
    ret = []
    my_dict = get_chinese_numeric()
    if char in my_dict:
        ret = my_dict[char]
    else:
        ret.append(char)
    return ret

def chinese_numeric_to_int(char):
    ret = None
    my_dict = get_chinese_numeric()
    for i in my_dict:
        for item in my_dict[i]:
            if char.lower() == item:
                ret = int(i)
                break
        if not ret is None:
            break
    return ret

def normalize_chinese_numeric(keyword):
    ret = ""
    for char in keyword:
        converted_int =  chinese_numeric_to_int(char)
        if not converted_int is None:
            ret += str(converted_int)
    return ret

def find_continuous_number(text):
    chars = "0123456789"
    return find_continuous_pattern(chars, text)

def find_continuous_text(text):
    chars = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return find_continuous_pattern(chars, text)

def find_continuous_pattern(allowed_char, text):
    ret = ""
    is_allowed_char_start = False
    for char in text:
        #print("char:", char)
        if char in allowed_char:
            if len(ret)==0 and not is_allowed_char_start:
                is_allowed_char_start = True
            if is_allowed_char_start:
                ret += char
        else:
            # make not continuous
            is_allowed_char_start = False
    return ret

def is_all_alpha_or_numeric(text):
    ret = False
    alpha_count = 0
    numeric_count = 0
    for char in text:
        try:
            if char.encode('UTF-8').isalpha():
                alpha_count += 1
        except Exception as exc:
            pass

        #if char.isnumeric():
        if char.isdigit():
            numeric_count += 1

    if (alpha_count + numeric_count) == len(text):
        ret = True

    #print("text/is_all_alpha_or_numeric:",text,ret)
    return ret

def get_brave_bin_path():
    brave_path = ""
    if platform.system() == 'Windows':
        brave_path = "C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe"
        if not os.path.exists(brave_path):
            brave_path = os.path.expanduser('~') + "\\AppData\\Local\\BraveSoftware\\Brave-Browser\\Application\\brave.exe"
        if not os.path.exists(brave_path):
            brave_path = "C:\\Program Files (x86)\\BraveSoftware\\Brave-Browser\\Application\\brave.exe"
        if not os.path.exists(brave_path):
            brave_path = "D:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe"

    if platform.system() == 'Linux':
        brave_path = "/usr/bin/brave-browser"

    if platform.system() == 'Darwin':
        brave_path = '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser'

    return brave_path


# convert web string to reg pattern
def convert_string_to_pattern(my_str, dynamic_length=True):
    my_hint_anwser_length = len(my_str)
    my_formated = ""
    if my_hint_anwser_length > 0:
        my_anwser_symbols = "()[]<>{}-"
        for idx in range(my_hint_anwser_length):
            char = my_str[idx:idx+1]

            if char in my_anwser_symbols:
                my_formated += ('\\' + char)
                continue

            pattern = re.compile("[A-Z]")
            match_result = pattern.match(char)
            #print("match_result A:", match_result)
            if not match_result is None:
                my_formated += "[A-Z]"

            pattern = re.compile("[a-z]")
            match_result = pattern.match(char)
            #print("match_result a:", match_result)
            if not match_result is None:
                my_formated += "[a-z]"

            pattern = re.compile(r"[\d]")
            match_result = pattern.match(char)
            #print("match_result d:", match_result)
            if not match_result is None:
                my_formated += r"[\d]"

        # for dynamic length
        if dynamic_length:
            for i in range(10):
                my_formated = my_formated.replace("[A-Z][A-Z]","[A-Z]")
                my_formated = my_formated.replace("[a-z][a-z]","[a-z]")
                my_formated = my_formated.replace(r"[\d][\d]",r"[\d]")

            my_formated = my_formated.replace("[A-Z]","[A-Z]+")
            my_formated = my_formated.replace("[a-z]","[a-z]+")
            my_formated = my_formated.replace(r"[\d]",r"[\d]+")
    return my_formated

def guess_answer_list_from_multi_options(tmp_text, config_dict=None):
    debug = create_debug_logger(config_dict)

    options_list = []
    matched_pattern = ""
    if len(options_list) == 0:
        if '【' in tmp_text and '】' in tmp_text:
            pattern = '【.{1,4}】'
            options_list = re.findall(pattern, tmp_text)
            if len(options_list) <= 2:
                options_list = []
            else:
                matched_pattern = pattern

    if len(options_list) == 0:
        if '(' in tmp_text and ')' in tmp_text:
            pattern = r'\(.{1,4}\)'
            options_list = re.findall(pattern, tmp_text)
            if len(options_list) <= 2:
                options_list = []
            else:
                matched_pattern = pattern

    if len(options_list) == 0:
        if '[' in tmp_text and ']' in tmp_text:
            pattern = r'\[.{1,4}\]'
            options_list = re.findall(pattern, tmp_text)
            if len(options_list) <= 2:
                options_list = []
            else:
                matched_pattern = pattern

    if len(options_list) == 0:
        if "\n" in tmp_text and ')' in tmp_text:
            pattern = r"\n.{1,4}\)"
            options_list = re.findall(pattern, tmp_text)
            if len(options_list) <= 2:
                options_list = []
            else:
                matched_pattern = pattern

    if len(options_list) == 0:
        if "\n" in tmp_text and ']' in tmp_text:
            pattern = r"\n.{1,4}\]"
            options_list = re.findall(pattern, tmp_text)
            if len(options_list) <= 2:
                options_list = []
            else:
                matched_pattern = pattern

    if len(options_list) == 0:
        if "\n" in tmp_text and '】' in tmp_text:
            pattern = "\\n.{1,4}】"
            options_list = re.findall(pattern, tmp_text)
            if len(options_list) <= 2:
                options_list = []
            else:
                matched_pattern = pattern

    if len(options_list) == 0:
        if "\n" in tmp_text and ':' in tmp_text:
            pattern = "\\n.{1,4}:"
            options_list = re.findall(pattern, tmp_text)
            if len(options_list) <= 2:
                options_list = []
            else:
                matched_pattern = pattern

    if len(options_list) == 0:
        if " " in tmp_text and '?' in tmp_text:
            if ('.' in tmp_text or ':' in tmp_text or ')' in tmp_text or ']' in tmp_text or '>' in tmp_text):
                pattern = r"[ /\n\|;\.\?]{1}.{1}[\.:)\]>]{1}.{2,3}"
                options_list = re.findall(pattern, tmp_text)
                if len(options_list) <= 2:
                    options_list = []
                else:
                    formated_list = []
                    for new_item in options_list:
                        new_item = new_item.strip()
                        if new_item[:1] == ".":
                            new_item = new_item[1:]
                        if new_item[:1] == "?":
                            new_item = new_item[1:]
                        if new_item[:1] == "|":
                            new_item = new_item[1:]
                        if new_item[:1] == ";":
                            new_item = new_item[1:]
                        if new_item[:1] == "/":
                            new_item = new_item[1:]
                        new_item = new_item.strip()
                        new_item = new_item[:1]
                        formated_list.append(new_item)
                    options_list = formated_list

                    matched_pattern = pattern

    debug.log("matched pattern:", matched_pattern)

    # default remove quota
    is_trim_quota = not check_answer_keep_symbol(tmp_text)
    debug.log("is_trim_quota:", is_trim_quota)

    return_list = []
    if len(options_list) > 0:
        options_list_length = len(options_list)
        debug.log("options_list_length:", options_list_length)
        debug.log("options_list:", options_list)
        if options_list_length > 2:
            is_all_options_same_length = True
            options_length_count = {}
            for i in range(options_list_length-1):
                current_option_length = len(options_list[i])
                next_option_length = len(options_list[i+1])
                if current_option_length != next_option_length:
                    is_all_options_same_length = False
                if current_option_length in options_length_count:
                    options_length_count[current_option_length] += 1
                else:
                    options_length_count[current_option_length] = 1

            debug.log("is_all_options_same_length:", is_all_options_same_length)

            if is_all_options_same_length:
                return_list = []
                for each_option in options_list:
                    if len(each_option) > 2:
                        if is_trim_quota:
                            return_list.append(each_option[1:-1])
                        else:
                            return_list.append(each_option)
                    else:
                        return_list.append(each_option)
            else:
                #print("options_length_count:", options_length_count)
                if len(options_length_count) > 0:
                    target_option_length = 0
                    most_length_count = 0
                    for k in options_length_count.keys():
                        if options_length_count[k] > most_length_count:
                            most_length_count = options_length_count[k]
                            target_option_length = k
                    #print("most_length_count:", most_length_count)
                    #print("target_option_length:", target_option_length)
                    if target_option_length > 0:
                        return_list = []
                        for each_option in options_list:
                            current_option_length = len(each_option)
                            if current_option_length == target_option_length:
                                if is_trim_quota:
                                    return_list.append(each_option[1:-1])
                                else:
                                    return_list.append(each_option)

    # something is wrong, give up when option equal 2 options.
    if len(return_list) <= 2:
        return_list = []

    # remove chinese work options.
    if len(options_list) > 0:
        new_list = []
        for item in return_list:
            if is_all_alpha_or_numeric(item):
                new_list.append(item)
        if len(new_list) >=3:
            return_list = new_list

    return return_list


#PS: this may get a wrong answer list. XD
def guess_answer_list_from_symbols(captcha_text_div_text):
    return_list = []
    # need replace to space to get first options.
    tmp_text = captcha_text_div_text
    tmp_text = tmp_text.replace('?',' ')
    tmp_text = tmp_text.replace('？',' ')
    tmp_text = tmp_text.replace('。',' ')

    delimitor_symbols_left = [u"(","[","{", " ", " ", " ", " "]
    delimitor_symbols_right = [u")","]","}", ":", ".", ")", "-"]
    idx = -1
    for idx in range(len(delimitor_symbols_left)):
        symbol_left = delimitor_symbols_left[idx]
        symbol_right = delimitor_symbols_right[idx]
        if symbol_left in tmp_text and symbol_right in tmp_text and '半形' in tmp_text:
            hint_list = re.findall('\\'+ symbol_left + '[\\w]+\\'+ symbol_right , tmp_text)
            #print("hint_list:", hint_list)
            if not hint_list is None:
                if len(hint_list) > 1:
                    return_list = []
                    my_answer_delimitor = symbol_right
                    for options in hint_list:
                        if len(options) > 2:
                            my_anwser = options[1:-1]
                            #print("my_anwser:",my_anwser)
                            if len(my_anwser) > 0:
                                return_list.append(my_anwser)

        if len(return_list) > 0:
            break
    return return_list

def get_offical_hint_string_from_symbol(symbol, tmp_text, config_dict=None):
    debug = create_debug_logger(config_dict)

    offical_hint_string = ""
    if symbol in tmp_text:
        # start to guess offical hint
        if offical_hint_string == "":
            if '【' in tmp_text and '】' in tmp_text:
                hint_list = re.findall('【.*?】', tmp_text)
                if not hint_list is None:
                    debug.log("hint_list:", hint_list)
                    for hint in hint_list:
                        if symbol in hint:
                            offical_hint_string = hint[1:-1]
                            break
        if offical_hint_string == "":
            if '(' in tmp_text and ')' in tmp_text:
                hint_list = re.findall(r'\(.*?\)', tmp_text)
                if not hint_list is None:
                    debug.log(r"\(.*?\)hint_list:", hint_list)
                    for hint in hint_list:
                        if symbol in hint:
                            offical_hint_string = hint[1:-1]
                            break
        if offical_hint_string == "":
            if '[' in tmp_text and ']' in tmp_text:
                hint_list = re.findall('[.*?]', tmp_text)
                if not hint_list is None:
                    debug.log("[.*?]hint_list:", hint_list)
                    for hint in hint_list:
                        if symbol in hint:
                            offical_hint_string = hint[1:-1]
                            break
        if offical_hint_string == "":
            offical_hint_string = tmp_text
    return offical_hint_string


def guess_answer_list_from_hint(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text, config_dict=None):
    debug = create_debug_logger(config_dict)

    tmp_text = format_question_string(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text)

    my_question = ""
    my_options = ""
    offical_hint_string = ""
    offical_hint_string_anwser = ""
    my_anwser_formated = ""
    my_answer_delimitor = ""

    if my_question == "":
        if "?" in tmp_text:
            question_index = tmp_text.find("?")
            my_question = tmp_text[:question_index+1]
    if my_question == "":
        if "。" in tmp_text:
            question_index = tmp_text.find("。")
            my_question = tmp_text[:question_index+1]
    if my_question == "":
        my_question = tmp_text
    #print("my_question:", my_question)

    # ps: hint_list is not options list

    if offical_hint_string == "":
        # for: 若你覺得答案為 a，請輸入 a
        if '答案' in tmp_text and CONST_INPUT_SYMBOL in tmp_text:
            offical_hint_string = get_offical_hint_string_from_symbol(CONST_INPUT_SYMBOL, tmp_text, config_dict)
        if len(offical_hint_string) > 0:
            right_part = offical_hint_string.split(CONST_INPUT_SYMBOL)[1]
            #print("right_part:", right_part)
            if len(offical_hint_string) == len(tmp_text):
                offical_hint_string = right_part

            new_hint = find_continuous_text(right_part)
            if len(new_hint) > 0:
                # TODO: 答案為B需填入Bb)
                #if '答案' in offical_hint_string and CONST_INPUT_SYMBOL in offical_hint_string:
                offical_hint_string_anwser = new_hint


    if offical_hint_string == "":
        offical_hint_string = get_offical_hint_string_from_symbol(CONST_EXAMPLE_SYMBOL, tmp_text, config_dict)
        if len(offical_hint_string) > 0:
            right_part = offical_hint_string.split(CONST_EXAMPLE_SYMBOL)[1]
            if len(offical_hint_string) == len(tmp_text):
                offical_hint_string = right_part

            # PS: find first text will only get B char in this case: 答案為B需填入Bb)
            new_hint = find_continuous_text(right_part)
            if len(new_hint) > 0:
                offical_hint_string_anwser = new_hint

    # resize offical_hint_string_anwser for options contains in hint string.
    #print("offical_hint_string_anwser:", offical_hint_string_anwser)
    if len(offical_hint_string_anwser) > 0:
        offical_hint_string = offical_hint_string.split(offical_hint_string_anwser)[0]

    debug.log("offical_hint_string:", offical_hint_string)

    # try rule4:
    # get hint from rule 3: without '(' & '), but use "*"
    if len(offical_hint_string) == 0:
        target_symbol = "*"
        if target_symbol in tmp_text :
            star_index = tmp_text.find(target_symbol)
            space_index = tmp_text.find(" ", star_index + len(target_symbol))
            offical_hint_string = tmp_text[star_index: space_index]

    # is need to merge next block
    if len(offical_hint_string) > 0:
        target_symbol = offical_hint_string + " "
        if target_symbol in tmp_text :
            star_index = tmp_text.find(target_symbol)
            next_block_index = star_index + len(target_symbol)
            space_index = tmp_text.find(" ", next_block_index)
            next_block = tmp_text[next_block_index: space_index]
            if CONST_EXAMPLE_SYMBOL in next_block:
                offical_hint_string += ' ' + next_block

    # try rule5:
    # get hint from rule 3: n個半形英文大寫
    if len(offical_hint_string) == 0:
        target_symbol = "個半形英文大寫"
        if target_symbol in tmp_text :
            star_index = tmp_text.find(target_symbol)
            space_index = tmp_text.find(" ", star_index)
            answer_char_count = tmp_text[star_index-1:star_index]
            if answer_char_count.isnumeric():
                answer_char_count =  chinese_numeric_to_int(answer_char_count)
                if answer_char_count is None:
                    answer_char_count = '0'

                star_index -= 1
                offical_hint_string_anwser = 'A' * int(answer_char_count)
            offical_hint_string = tmp_text[star_index: space_index]

        target_symbol = "個英文大寫"
        if target_symbol in tmp_text :
            star_index = tmp_text.find(target_symbol)
            space_index = tmp_text.find(" ", star_index)
            answer_char_count = tmp_text[star_index-1:star_index]
            if answer_char_count.isnumeric():
                answer_char_count =  chinese_numeric_to_int(answer_char_count)
                if answer_char_count is None:
                    answer_char_count = '0'

                star_index -= 1
                offical_hint_string_anwser = 'A' * int(answer_char_count)
            offical_hint_string = tmp_text[star_index: space_index]

        target_symbol = "個半形英文小寫"
        if target_symbol in tmp_text :
            star_index = tmp_text.find(target_symbol)
            space_index = tmp_text.find(" ", star_index)
            answer_char_count = tmp_text[star_index-1:star_index]
            if answer_char_count.isnumeric():
                answer_char_count =  chinese_numeric_to_int(answer_char_count)
                if answer_char_count is None:
                    answer_char_count = '0'

                star_index -= 1
                offical_hint_string_anwser = 'a' * int(answer_char_count)
            offical_hint_string = tmp_text[star_index: space_index]

        target_symbol = "個英文小寫"
        if target_symbol in tmp_text :
            star_index = tmp_text.find(target_symbol)
            space_index = tmp_text.find(" ", star_index)
            answer_char_count = tmp_text[star_index-1:star_index]
            if answer_char_count.isnumeric():
                answer_char_count =  chinese_numeric_to_int(answer_char_count)
                if answer_char_count is None:
                    answer_char_count = '0'

                star_index -= 1
                offical_hint_string_anwser = 'a' * int(answer_char_count)
            offical_hint_string = tmp_text[star_index: space_index]

        target_symbol = "個英數半形字"
        if target_symbol in tmp_text :
            star_index = tmp_text.find(target_symbol)
            space_index = tmp_text.find(" ", star_index)
            answer_char_count = tmp_text[star_index-1:star_index]
            if answer_char_count.isnumeric():
                answer_char_count =  chinese_numeric_to_int(answer_char_count)
                if answer_char_count is None:
                    answer_char_count = '0'

                star_index -= 1
                my_anwser_formated = r'[A-Za-z\d]' * int(answer_char_count)
            offical_hint_string = tmp_text[star_index: space_index]

        target_symbol = "個半形"
        if target_symbol in tmp_text :
            star_index = tmp_text.find(target_symbol)
            space_index = tmp_text.find(" ", star_index)
            answer_char_count = tmp_text[star_index-1:star_index]
            if answer_char_count.isnumeric():
                answer_char_count =  chinese_numeric_to_int(answer_char_count)
                if answer_char_count is None:
                    answer_char_count = '0'

                star_index -= 1
                my_anwser_formated = r'[A-Za-z\d]' * int(answer_char_count)
            offical_hint_string = tmp_text[star_index: space_index]

    if len(offical_hint_string) > 0:
        debug.log("offical_hint_string_anwser:", offical_hint_string_anwser)
        my_anwser_formated = convert_string_to_pattern(offical_hint_string_anwser)

    my_options = tmp_text
    if len(my_question) < len(tmp_text):
        my_options = my_options.replace(my_question,"")
    my_options = my_options.replace(offical_hint_string,"")

    # try rule7:
    # check is chinese/english in question, if match, apply my_options rule.
    if len(offical_hint_string) > 0:
        tmp_text_org = captcha_text_div_text
        if CONST_EXAMPLE_SYMBOL in tmp_text:
            tmp_text_org = tmp_text_org.replace('Ex:','ex:')
            target_symbol = "ex:"
            if target_symbol in tmp_text_org :
                star_index = tmp_text_org.find(target_symbol)
                my_options = tmp_text_org[star_index-1:]

    debug.log("tmp_text:", tmp_text)
    debug.log("my_options:", my_options)

    if len(my_anwser_formated) > 0:
        allow_delimitor_symbols = ")].: }"
        pattern = re.compile(my_anwser_formated)
        search_result = pattern.search(my_options)
        if not search_result is None:
            (span_start, span_end) = search_result.span()
            maybe_delimitor=""
            if len(my_options) > (span_end+1)+1:
                maybe_delimitor = my_options[span_end+0:span_end+1]
            if maybe_delimitor in allow_delimitor_symbols:
                my_answer_delimitor = maybe_delimitor

    debug.log("my_answer_delimitor:", my_answer_delimitor)

    # default remove quota
    is_trim_quota = not check_answer_keep_symbol(tmp_text)
    debug.log("is_trim_quota:", is_trim_quota)

    return_list = []
    if len(my_anwser_formated) > 0:
        new_pattern = my_anwser_formated
        if len(my_answer_delimitor) > 0:
            new_pattern = my_anwser_formated + '\\' + my_answer_delimitor

        return_list = re.findall(new_pattern, my_options)
        debug.log("my_anwser_formated:", my_anwser_formated)
        debug.log("new_pattern:", new_pattern)
        debug.log("return_list:" , return_list)

        if not return_list is None:
            if len(return_list) == 1:
                # re-sample for this case.
                return_list = re.findall(my_anwser_formated, my_options)

            if len(return_list) == 1:
                # if use pattern to find matched only one, means it is for example text.
                return_list = None

        if not return_list is None:
            # clean delimitor
            if is_trim_quota:
                return_list_length = len(return_list)
                if return_list_length >= 1:
                    if len(my_answer_delimitor) > 0:
                        for idx in range(return_list_length):
                            return_list[idx]=return_list[idx].replace(my_answer_delimitor,'')
                debug.log("cleaned return_list:" , return_list)

        if return_list is None:
            return_list = []

    return return_list, offical_hint_string_anwser

def format_question_string(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text):
    tmp_text = captcha_text_div_text
    tmp_text = tmp_text.replace('  ',' ')
    tmp_text = tmp_text.replace('：',':')
    # for hint
    tmp_text = tmp_text.replace('*','*')

    # stop word.
    tmp_text = tmp_text.replace('輸入法','')
    tmp_text = tmp_text.replace('請問','')
    tmp_text = tmp_text.replace('請將','')
    tmp_text = tmp_text.replace('請在','')
    tmp_text = tmp_text.replace('請以','')
    tmp_text = tmp_text.replace('請回答','')
    tmp_text = tmp_text.replace('請','')

    # replace ex.
    tmp_text = tmp_text.replace('例如', CONST_EXAMPLE_SYMBOL)
    tmp_text = tmp_text.replace('如:', CONST_EXAMPLE_SYMBOL)
    tmp_text = tmp_text.replace('如為', CONST_EXAMPLE_SYMBOL+'為')

    tmp_text = tmp_text.replace('舉例', CONST_EXAMPLE_SYMBOL)
    if not CONST_EXAMPLE_SYMBOL in tmp_text:
        tmp_text = tmp_text.replace('例', CONST_EXAMPLE_SYMBOL)
    # important, maybe 例 & ex occurs at same time.
    tmp_text = tmp_text.replace('ex:', CONST_EXAMPLE_SYMBOL)
    tmp_text = tmp_text.replace('Ex:', CONST_EXAMPLE_SYMBOL)

    #若你覺得
    #PS:這個，可能會造成更多問題，呵呵。
    SYMBOL_IF_LIST = ['假設','如果','若']
    for symbol_if in SYMBOL_IF_LIST:
        if symbol_if in tmp_text and '答案' in tmp_text:
            tmp_text = tmp_text.replace('覺得', '')
            tmp_text = tmp_text.replace('認為', '')
            tmp_text = tmp_text.replace(symbol_if + '你答案', CONST_EXAMPLE_SYMBOL + '答案')
            tmp_text = tmp_text.replace(symbol_if + '答案', CONST_EXAMPLE_SYMBOL + '答案')

    tmp_text = tmp_text.replace('填入', CONST_INPUT_SYMBOL)

    #tmp_text = tmp_text.replace('[','(')
    #tmp_text = tmp_text.replace(']',')')
    tmp_text = tmp_text.replace('？','?')

    tmp_text = tmp_text.replace('（','(')
    tmp_text = tmp_text.replace('）',')')

    return tmp_text

def permutations(iterable, r=None):
    pool = tuple(iterable)
    n = len(pool)
    r = n if r is None else r
    if r > n:
        return
    indices = list(range(n))
    cycles = list(range(n, n-r, -1))
    yield tuple(pool[i] for i in indices[:r])
    while n:
        for i in reversed(range(r)):
            cycles[i] -= 1
            if cycles[i] == 0:
                indices[i:] = indices[i+1:] + indices[i:i+1]
                cycles[i] = n - i
            else:
                j = cycles[i]
                indices[i], indices[-j] = indices[-j], indices[i]
                yield tuple(pool[i] for i in indices[:r])
                break
        else:
            return

def get_answer_list_by_question(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text, config_dict=None):
    debug = create_debug_logger(config_dict)

    return_list = []

    tmp_text = format_question_string(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text)

    # guess answer list from multi-options: 【】() []
    if len(return_list)==0:
        return_list = guess_answer_list_from_multi_options(tmp_text, config_dict)
    debug.log("captcha_text_div_text:", captcha_text_div_text)
    if len(return_list) > 0:
        debug.log("found, guess_answer_list_from_multi_options:", return_list)

    offical_hint_string_anwser = ""
    if len(return_list)==0:
        return_list, offical_hint_string_anwser = guess_answer_list_from_hint(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text, config_dict)
    else:
        is_match_factorial = False
        mutiple = 0

        return_list_2, offical_hint_string_anwser = guess_answer_list_from_hint(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text, config_dict)
        if return_list_2 is None:
            if len(offical_hint_string_anwser) >=3:
                if len(return_list) >=3:
                    mutiple = int(len(offical_hint_string_anwser) / len(return_list[0]))
                    if mutiple >=3 :
                        is_match_factorial = True

        debug.log("mutiple:", mutiple)
        debug.log("is_match_factorial:", is_match_factorial)
        if is_match_factorial:
            is_match_factorial = False
            order_string_list = ['排列','排序','依序','順序','遞增','遞減','升冪','降冪','新到舊','舊到新','小到大','大到小','高到低','低到高']
            for order_string in order_string_list:
                if order_string in tmp_text:
                    is_match_factorial = True

        if is_match_factorial:
            new_array = permutations(return_list, mutiple)
            #print("new_array:", new_array)

            return_list = []
            for item_tuple in new_array:
                return_list.append(''.join(item_tuple))

        if len(return_list) > 0:
            debug.log("found, guess_answer_list_from_hint:", return_list)

    if len(return_list)==0:
        return_list = guess_answer_list_from_symbols(captcha_text_div_text)
        if len(return_list) > 0:
            debug.log("found, guess_answer_list_from_symbols:", return_list)

    return return_list


def get_matched_blocks_by_keyword_item_set(config_dict, auto_select_mode, keyword_item_set, formated_area_list):
    debug = create_debug_logger(config_dict)

    matched_blocks = []
    for row in formated_area_list:
        row_text = ""
        row_html = ""
        try:
            #row_text = row.text
            row_html = row.get_attribute('innerHTML')
            row_text = remove_html_tags(row_html)
        except Exception as exc:
            debug.log(exc)
            # error, exit loop
            break

        if len(row_text) > 0:
            if reset_row_text_if_match_keyword_exclude(config_dict, row_text):
                row_text = ""

        if len(row_text) > 0:
            # start to compare, normalize all.
            row_text = format_keyword_string(row_text)
            debug.log("row_text:", row_text)

            is_match_all = False
            if ' ' in keyword_item_set:
                keyword_item_array = keyword_item_set.split(' ')
                is_match_all = True
                for keyword_item in keyword_item_array:
                    keyword_item = format_keyword_string(keyword_item)
                    if not keyword_item in row_text:
                        is_match_all = False
            else:
                exclude_item = format_keyword_string(keyword_item_set)
                if exclude_item in row_text:
                    is_match_all = True

            if is_match_all:
                matched_blocks.append(row)

                # only need first row.
                if auto_select_mode == CONST_FROM_TOP_TO_BOTTOM:
                    break
    return matched_blocks


def get_target_index_by_mode(list_length, auto_select_mode):
    """
    Calculate target index based on selection mode.

    This is the foundational function for selection mode logic.
    Use this when you need an index (e.g., for JavaScript DOM operations).
    Use get_target_item_from_matched_list() when you need the actual object.

    Args:
        list_length: Length of the list to select from
        auto_select_mode: Selection mode. Supports both formats:
                         - Space format: "from top to bottom", "from bottom to top"
                         - Underscore format: "from_top_to_bottom", "from_bottom_to_top"

    Returns:
        int: Target index, or None if list_length <= 0

    Example:
        # Before (repeated 8+ times in codebase):
        if mode == "from bottom to top":
            idx = len(items) - 1
        elif mode == "center":
            idx = len(items) // 2
        elif mode == "random":
            idx = random.randint(0, len(items) - 1)
        else:
            idx = 0

        # After (1 line):
        idx = get_target_index_by_mode(len(items), mode)
    """
    if list_length <= 0:
        return None

    # Normalize mode format: convert underscore to space for compatibility
    # This allows both "from_bottom_to_top" and "from bottom to top" formats
    mode = auto_select_mode.replace('_', ' ') if auto_select_mode else ""

    if mode == CONST_FROM_BOTTOM_TO_TOP:
        return list_length - 1
    elif mode == CONST_CENTER:
        return list_length // 2
    elif mode == CONST_RANDOM:
        return random.randint(0, list_length - 1)
    else:  # CONST_FROM_TOP_TO_BOTTOM or default
        return 0


def get_target_item_from_matched_list(matched_blocks, auto_select_mode):
    """
    Get target item from matched list based on selection mode.

    This is a higher-level function that returns the actual object.
    Internally uses get_target_index_by_mode() for index calculation.

    Args:
        matched_blocks: List of matched items (can be any type)
        auto_select_mode: Selection mode

    Returns:
        The selected item from the list, or None if list is empty/None
    """
    if matched_blocks is None or len(matched_blocks) == 0:
        return None

    target_index = get_target_index_by_mode(len(matched_blocks), auto_select_mode)
    return matched_blocks[target_index] if target_index is not None else None


def get_debug_mode(config_dict):
    """
    Safely read debug mode setting from config.

    Consolidates 6 different access patterns found in codebase:
    - Pattern 1: config_dict["advanced"]["verbose"] (HIGH RISK - KeyError)
    - Pattern 2: config_dict["advanced"].get("verbose", False)
    - Pattern 3: config_dict.get("advanced", {}).get("verbose", False) (SAFEST)

    Args:
        config_dict: Configuration dictionary

    Returns:
        bool: Debug mode status, defaults to False

    Example:
        # Before (6 different patterns, 80+ locations):
        show_debug_message = config_dict["advanced"]["verbose"]

        # After (unified):
        show_debug_message = get_debug_mode(config_dict)
    """
    try:
        return config_dict.get("advanced", {}).get("verbose", False)
    except:
        return False


class DebugLogger:
    """Unified debug output. Timestamp controlled by show_timestamp setting."""

    def __init__(self, config_dict=None, enabled=None):
        if enabled is not None:
            self.enabled = enabled
        elif config_dict:
            self.enabled = get_debug_mode(config_dict)
        else:
            self.enabled = False

    def log(self, *args):
        if not self.enabled or not args:
            return
        text = " ".join(str(a) for a in args)
        print(text)


def create_debug_logger(config_dict=None, enabled=None):
    """Create DebugLogger instance."""
    return DebugLogger(config_dict, enabled)


def get_reload_interval(config_dict, default=0):
    """Return the seconds to wait before the next auto reload.

    With the range setting on, auto_reload_page_interval is the lower bound
    and auto_reload_page_interval_max the upper bound, and each call draws a
    new value. Anything that is not a valid range returns the interval as is,
    so 0 still means reload disabled and a hand-edited value behaves as before.

    Args:
        config_dict: Configuration dictionary
        default: Value used when auto_reload_page_interval is missing

    Returns:
        The wait in seconds, or the configured value unchanged
    """
    advanced = config_dict.get("advanced", {})
    interval = advanced.get("auto_reload_page_interval", default)
    if not advanced.get("auto_reload_page_interval_range", False):
        return interval

    upper = advanced.get("auto_reload_page_interval_max", 0)
    for value in (interval, upper):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return interval
    if not 0 < interval < upper:
        return interval

    # Clamp because rounding can step outside a very narrow range.
    return max(interval, min(upper, round(random.uniform(interval, upper), 2)))


def format_keyword_for_config(keyword_string):
    """Convert plain keywords (a;b) to the stored settings.json format ("a","b").

    Input that is already in the stored format is returned unchanged.
    """
    stored = parse_keyword_string_to_array(keyword_string)
    if stored and all(isinstance(item, str) for item in stored):
        return keyword_string
    items = [item.strip() for item in keyword_string.replace('"', '').split(CONST_KEYWORD_DELIMITER)]
    return ",".join(json.dumps(item, ensure_ascii=False) for item in items if item)


def parse_keyword_string_to_array(keyword_string):
    """
    Parse keyword string to array using JSON format.

    Expected input format: '"keyword1","keyword2"' or '"keyword1 sub1","keyword2"'
    Inner space = AND logic, outer comma = OR logic.

    This function only handles parsing. For custom fallback logic,
    check the return value and implement fallback at call site.

    Args:
        keyword_string: Comma-separated quoted keywords

    Returns:
        list: Parsed keywords, or empty list on failure

    Example:
        parse_keyword_string_to_array('"VIP","1F"') -> ["VIP", "1F"]
        parse_keyword_string_to_array('"VIP Rock Area"') -> ["VIP Rock Area"]
        parse_keyword_string_to_array('') -> []
        parse_keyword_string_to_array('invalid') -> []

    Note:
        For locations requiring custom fallback (e.g., comma split, semicolon split),
        implement fallback at call site:

        keywords = parse_keyword_string_to_array(keyword)
        if not keywords:
            keywords = [kw.strip() for kw in keyword.split(',') if kw.strip()]
    """
    if not keyword_string or not keyword_string.strip():
        return []
    try:
        return json.loads("[" + keyword_string + "]")
    except:
        return []


def get_matched_blocks_by_keyword(config_dict, auto_select_mode, keyword_string, formated_area_list):
    keyword_array = parse_keyword_string_to_array(keyword_string)

    matched_blocks = []
    for keyword_item_set in keyword_array:
        matched_blocks = get_matched_blocks_by_keyword_item_set(config_dict, auto_select_mode, keyword_item_set, formated_area_list)
        if len(matched_blocks) > 0:
            break
    return matched_blocks


def is_row_match_keyword(keyword_string, row_text):
    # clean stop word.
    row_text = format_keyword_string(row_text)

    is_match_keyword = True
    if len(keyword_string) > 0 and len(row_text) > 0:
        is_match_keyword = False
        keyword_array = []
        try:
            keyword_array = json.loads("["+ keyword_string +"]")
        except Exception as exc:
            keyword_array = []
        for item_list in keyword_array:
            if len(item_list) > 0:
                if ' ' in item_list:
                    keyword_item_array = item_list.split(' ')
                    is_match_all_exclude = True
                    for each_item in keyword_item_array:
                        each_item = format_keyword_string(each_item)
                        if not each_item in row_text:
                            is_match_all_exclude = False
                    if is_match_all_exclude:
                        is_match_keyword = True
                else:
                    item_list = format_keyword_string(item_list)
                    if item_list in row_text:
                        is_match_keyword = True
            else:
                # match all.
                is_match_keyword = True
            if is_match_keyword:
                break
    return is_match_keyword

def reset_row_text_if_match_keyword_exclude(config_dict, row_text):
    area_keyword_exclude = config_dict["keyword_exclude"]
    if len(area_keyword_exclude) > 0:
        return is_row_match_keyword(area_keyword_exclude, row_text)
    else:
        return False


def yii_captcha_hash(code):
    """Yii2 CaptchaAction generateValidationHash: sum(ord(c) << i for i, c)."""
    return sum(ord(c) << i for i, c in enumerate(code.lower()))

def yii_captcha_verify(answer, hash1):
    """Verify 4-char OCR answer against Yii2 captcha hash1."""
    return bool(answer) and len(answer) == 4 and yii_captcha_hash(answer) == hash1

def yii_captcha_edit1(pred, expected_hash):
    """Find edit-distance-1 corrections that match expected_hash.
    Returns list of corrected candidates (a-z charset, length 4)."""
    pred = pred.lower()
    length = 4
    candidates = []
    for pos in range(length):
        fixed_sum = sum(ord(pred[j]) << j for j in range(length) if j != pos)
        remainder = expected_hash - fixed_sum
        shift = 1 << pos
        if remainder > 0 and remainder % shift == 0:
            c_code = remainder // shift
            if 97 <= c_code <= 122 and chr(c_code) != pred[pos]:
                corrected = list(pred)
                corrected[pos] = chr(c_code)
                candidates.append(''.join(corrected))
    return candidates


def guess_tixcraft_question(driver, question_text, config_dict=None):
    debug = create_debug_logger(config_dict)

    answer_list = []

    formated_html_text = ""
    if len(question_text) > 0:
        # format question text.
        formated_html_text = question_text
        formated_html_text = format_quota_string(formated_html_text)

        if '【' in formated_html_text and '】' in formated_html_text:
            pass

    debug.log("formated_html_text:", formated_html_text)

    # start to guess answer
    inferred_answer_string = None

    if inferred_answer_string is None:
        if '輸入"YES"' in formated_html_text:
            if '已詳閱' in formated_html_text or '請詳閱' in formated_html_text:
                if '同意' in formated_html_text:
                    inferred_answer_string = 'YES'

    if inferred_answer_string is None:
        if '驗證碼' in formated_html_text or '驗證欄位' in formated_html_text:
            if '已詳閱' in formated_html_text or '請詳閱' in formated_html_text:
                if '輸入【同意】' in formated_html_text:
                    inferred_answer_string = '同意'

    if inferred_answer_string is None:
        if len(question_text) > 0:
            answer_list = get_answer_list_from_question_string(None, question_text, config_dict)
    else:
        answer_list = [answer_list]

    return answer_list

def get_answer_list_from_user_guess_string(config_dict, CONST_MAXBOT_ANSWER_ONLINE_FILE):
    local_array = []
    online_array = []

    user_guess_string = config_dict["advanced"]["user_guess_string"]
    if len(user_guess_string) > 0:
        # Direct JSON parsing (same logic as date_keyword in KKTIX date selection)
        # No need to call format_config_keyword_for_json() when reading from JSON
        # The value is already in JSON format: "測試","測試2"
        try:
            local_array = json.loads("["+ user_guess_string +"]")
        except Exception as exc:
            local_array = []

    # load from internet.
    # Resolve per-instance path so concurrent instances read their own answers.
    user_guess_string = ""
    answer_file_path = get_instance_state_path(CONST_MAXBOT_ANSWER_ONLINE_FILE)
    if os.path.exists(answer_file_path):
        try:
            with open(answer_file_path, "r") as text_file:
                user_guess_string = text_file.readline()
        except Exception as e:
            pass

    if len(user_guess_string) > 0:
        # Direct JSON parsing (same logic as date_keyword in KKTIX date selection)
        try:
            online_array = json.loads("["+ user_guess_string +"]")
        except Exception as exc:
            online_array = []

    # An unquoted number parses to int; callers strip() and compare strings.
    return [str(item) for item in local_array + online_array]

def extract_answer_by_question_pattern(answer_list, question_text):
    """
    Extract answer from answer_list based on question pattern (first/last N chars)

    Supported patterns:
    - Last N chars: 末X碼, 後X碼, 最後X碼, 末X位
    - First N chars: 前X碼, 首X碼, 前X位
    - Chinese numbers (一~十) are automatically converted

    Args:
        answer_list: List of user-provided answers
        question_text: Question text to analyze

    Returns:
        str or None: Extracted answer or None if no pattern matched
    """
    import re

    if not answer_list or not question_text:
        return None

    # Convert Chinese numbers to digits for pattern matching
    chinese_to_digit = {'一': '1', '二': '2', '三': '3', '四': '4', '五': '5',
                        '六': '6', '七': '7', '八': '8', '九': '9', '十': '10'}

    processed_question = question_text
    for cn, digit in chinese_to_digit.items():
        processed_question = processed_question.replace(cn, digit)

    # Pattern for last N chars (末X碼, 後X碼, 最後X碼, 末X位)
    last_n_patterns = [r'末(\d+)碼', r'後(\d+)碼', r'最後(\d+)碼', r'末(\d+)位']
    for pattern in last_n_patterns:
        match = re.search(pattern, processed_question)
        if match:
            n = int(match.group(1))
            for answer in answer_list:
                if len(answer) >= n:
                    return answer[-n:]

    # Pattern for first N chars (前X碼, 首X碼, 前X位)
    first_n_patterns = [r'前(\d+)碼', r'首(\d+)碼', r'前(\d+)位']
    for pattern in first_n_patterns:
        match = re.search(pattern, processed_question)
        if match:
            n = int(match.group(1))
            for answer in answer_list:
                if len(answer) >= n:
                    return answer[:n]

    return None

def check_answer_keep_symbol(captcha_text_div_text):
    is_need_keep_symbol = False

    # format text
    keep_symbol_tmp = captcha_text_div_text
    keep_symbol_tmp = keep_symbol_tmp.replace('也','須')
    keep_symbol_tmp = keep_symbol_tmp.replace('必須','須')

    keep_symbol_tmp = keep_symbol_tmp.replace('全都','都')
    keep_symbol_tmp = keep_symbol_tmp.replace('全部都','都')

    keep_symbol_tmp = keep_symbol_tmp.replace('一致','相同')
    keep_symbol_tmp = keep_symbol_tmp.replace('一樣','相同')
    keep_symbol_tmp = keep_symbol_tmp.replace('相等','相同')

    if '符號須都相同' in keep_symbol_tmp:
        is_need_keep_symbol = True

    if '符號都相同' in keep_symbol_tmp:
        is_need_keep_symbol = True

    if '符號須相同' in keep_symbol_tmp:
        is_need_keep_symbol = True

    # for: 大小寫含括號需一模一樣
    keep_symbol_tmp = keep_symbol_tmp.replace('含', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('和', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('與', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('還有', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('及', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('以及', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('需', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('必須', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('而且', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('且', '')
    keep_symbol_tmp = keep_symbol_tmp.replace('一模', '')
    #print("keep_symbol_tmp:", keep_symbol_tmp)
    if '大小寫括號相同' in keep_symbol_tmp:
        is_need_keep_symbol = True

    return is_need_keep_symbol

def kktix_get_web_datetime(registrationsNewApp_div, config_dict=None):
    debug = create_debug_logger(config_dict)

    web_datetime = None

    is_found_web_datetime = False

    el_web_datetime_list = None
    if not registrationsNewApp_div is None:
        try:
            el_web_datetime_list = registrationsNewApp_div.find_elements(By.TAG_NAME, 'td')
        except Exception as exc:
            debug.log("find td.ng-binding Exception")
            debug.log(exc)
            pass
        #print("is_found_web_datetime", is_found_web_datetime)

    if not el_web_datetime_list is None:
        el_web_datetime_list_count = len(el_web_datetime_list)
        if el_web_datetime_list_count > 0:
            el_web_datetime = None
            for el_web_datetime in el_web_datetime_list:
                el_web_datetime_text = None
                try:
                    el_web_datetime_text = el_web_datetime.text
                    debug.log("el_web_datetime_text:", el_web_datetime_text)
                except Exception as exc:
                    debug.log('parse web datetime fail:')
                    debug.log(exc)
                    pass

                if not el_web_datetime_text is None:
                    if len(el_web_datetime_text) > 0:
                        now = datetime.now()
                        #print("now:", now)
                        for guess_year in range(now.year,now.year+3):
                            current_year = str(guess_year)
                            if current_year in el_web_datetime_text:
                                if '/' in el_web_datetime_text:
                                    web_datetime = el_web_datetime_text
                                    is_found_web_datetime = True
                                    break
                        if is_found_web_datetime:
                            break
    else:
        print("find td.ng-binding fail")

    debug.log('is_found_web_datetime:', is_found_web_datetime)
    debug.log('web_datetime:', web_datetime)

    return web_datetime

def get_answer_string_from_web_date(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, registrationsNewApp_div, captcha_text_div_text, config_dict=None):
    debug = create_debug_logger(config_dict)

    inferred_answer_string = None

    is_need_parse_web_datetime = False
    # '半形阿拉伯數字' & '半形數字'
    if '半形' in captcha_text_div_text and '字' in captcha_text_div_text:
        if '演出日期' in captcha_text_div_text:
            is_need_parse_web_datetime = True
        if '活動日期' in captcha_text_div_text:
            is_need_parse_web_datetime = True
        if '表演日期' in captcha_text_div_text:
            is_need_parse_web_datetime = True
        if '開始日期' in captcha_text_div_text:
            is_need_parse_web_datetime = True
        if '演唱會日期' in captcha_text_div_text:
            is_need_parse_web_datetime = True
        if '展覽日期' in captcha_text_div_text:
            is_need_parse_web_datetime = True
        if '音樂會日期' in captcha_text_div_text:
            is_need_parse_web_datetime = True
    if 'the date of the show you purchased' in captcha_text_div_text:
        is_need_parse_web_datetime = True

    debug.log("is_need_parse_web_datetime:", is_need_parse_web_datetime)

    if is_need_parse_web_datetime:
        web_datetime = kktix_get_web_datetime(registrationsNewApp_div, config_dict)
        if not web_datetime is None:
            debug.log("web_datetime:", web_datetime)

            captcha_text_formatted = format_question_string(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text)
            debug.log("captcha_text_formatted", captcha_text_formatted)

            my_datetime_foramted = None

            # MMDD
            if my_datetime_foramted is None:
                if '4位半形' in captcha_text_formatted:
                    my_datetime_foramted = "%m%d"

            # for "如為2月30日，請輸入0230"
            if my_datetime_foramted is None:
                right_part = ""
                if CONST_EXAMPLE_SYMBOL in captcha_text_formatted:
                    right_part = captcha_text_formatted.split(CONST_EXAMPLE_SYMBOL)[1]

                if CONST_INPUT_SYMBOL in right_part:
                    right_part = right_part.split(CONST_INPUT_SYMBOL)[1]
                    number_text = find_continuous_number(right_part)

                    my_anwser_formated = convert_string_to_pattern(number_text, dynamic_length=False)
                    if my_anwser_formated == "[\\d][\\d][\\d][\\d][\\d][\\d][\\d][\\d]":
                        my_datetime_foramted = "%Y%m%d"
                    if my_anwser_formated == "[\\d][\\d][\\d][\\d]":
                        my_datetime_foramted = "%m%d"
                    #print("my_datetime_foramted:", my_datetime_foramted)

            debug.log("my_datetime_foramted", my_datetime_foramted)

            if my_datetime_foramted is None:
                now = datetime.now()
                for guess_year in range(now.year-4,now.year+2):
                    current_year = str(guess_year)
                    if current_year in captcha_text_formatted:
                        my_hint_index = captcha_text_formatted.find(current_year)
                        my_hint_anwser = captcha_text_formatted[my_hint_index:]
                        #print("my_hint_anwser:", my_hint_anwser)
                        # get after.
                        my_delimitor_symbol = CONST_EXAMPLE_SYMBOL
                        if my_delimitor_symbol in my_hint_anwser:
                            my_delimitor_index = my_hint_anwser.find(my_delimitor_symbol)
                            my_hint_anwser = my_hint_anwser[my_delimitor_index+len(my_delimitor_symbol):]
                        #print("my_hint_anwser:", my_hint_anwser)
                        # get before.
                        my_delimitor_symbol = '，'
                        if my_delimitor_symbol in my_hint_anwser:
                            my_delimitor_index = my_hint_anwser.find(my_delimitor_symbol)
                            my_hint_anwser = my_hint_anwser[:my_delimitor_index]
                        my_delimitor_symbol = '。'
                        if my_delimitor_symbol in my_hint_anwser:
                            my_delimitor_index = my_hint_anwser.find(my_delimitor_symbol)
                            my_hint_anwser = my_hint_anwser[:my_delimitor_index]
                        # PS: space may not is delimitor...
                        my_delimitor_symbol = ' '
                        if my_delimitor_symbol in my_hint_anwser:
                            my_delimitor_index = my_hint_anwser.find(my_delimitor_symbol)
                            my_hint_anwser = my_hint_anwser[:my_delimitor_index]
                        #remove last char.
                        remove_last_char_list = [')','(','.','。','）','（','[',']']
                        for check_char in remove_last_char_list:
                            if my_hint_anwser[-1:]==check_char:
                                my_hint_anwser = my_hint_anwser[:-1]

                        my_anwser_formated = convert_string_to_pattern(my_hint_anwser, dynamic_length=False)
                        if my_anwser_formated == "[\\d][\\d][\\d][\\d][\\d][\\d][\\d][\\d]":
                            my_datetime_foramted = "%Y%m%d"
                        if my_anwser_formated == "[\\d][\\d][\\d][\\d]/[\\d][\\d]/[\\d][\\d]":
                            my_datetime_foramted = "%Y/%m/%d"

                        debug.log("my_hint_anwser:", my_hint_anwser)
                        debug.log("my_anwser_formated:", my_anwser_formated)
                        debug.log("my_datetime_foramted:", my_datetime_foramted)
                        break

            if not my_datetime_foramted is None:
                my_delimitor_symbol = ' '
                if my_delimitor_symbol in web_datetime:
                    web_datetime = web_datetime[:web_datetime.find(my_delimitor_symbol)]
                date_time = datetime.strptime(web_datetime,"%Y/%m/%d")
                debug.log("our web date_time:", date_time)
                ans = None
                try:
                    if not date_time is None:
                        ans = date_time.strftime(my_datetime_foramted)
                except Exception as exc:
                    pass
                inferred_answer_string = ans
                debug.log("web date_time anwser:", ans)

    return inferred_answer_string

def get_answer_string_from_web_time(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, registrationsNewApp_div, captcha_text_div_text, config_dict=None):
    debug = create_debug_logger(config_dict)

    inferred_answer_string = None

    # parse '演出時間'
    is_need_parse_web_time = False
    if '半形' in captcha_text_div_text:
        if '演出時間' in captcha_text_div_text:
            is_need_parse_web_time = True
        if '表演時間' in captcha_text_div_text:
            is_need_parse_web_time = True
        if '開始時間' in captcha_text_div_text:
            is_need_parse_web_time = True
        if '演唱會時間' in captcha_text_div_text:
            is_need_parse_web_time = True
        if '展覽時間' in captcha_text_div_text:
            is_need_parse_web_time = True
        if '音樂會時間' in captcha_text_div_text:
            is_need_parse_web_time = True
        if 'the time of the show you purchased' in captcha_text_div_text:
            is_need_parse_web_time = True

    #print("is_need_parse_web_time", is_need_parse_web_time)
    if is_need_parse_web_time:
        web_datetime = None
        if not registrationsNewApp_div is None:
            web_datetime = kktix_get_web_datetime(registrationsNewApp_div, config_dict)
        if not web_datetime is None:
            tmp_text = format_question_string(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text)

            my_datetime_foramted = None

            if my_datetime_foramted is None:
                my_hint_anwser = tmp_text

                my_delimitor_symbol = CONST_EXAMPLE_SYMBOL
                if my_delimitor_symbol in my_hint_anwser:
                    my_delimitor_index = my_hint_anwser.find(my_delimitor_symbol)
                    my_hint_anwser = my_hint_anwser[my_delimitor_index+len(my_delimitor_symbol):]
                #print("my_hint_anwser:", my_hint_anwser)
                # get before.
                my_delimitor_symbol = '，'
                if my_delimitor_symbol in my_hint_anwser:
                    my_delimitor_index = my_hint_anwser.find(my_delimitor_symbol)
                    my_hint_anwser = my_hint_anwser[:my_delimitor_index]
                my_delimitor_symbol = '。'
                if my_delimitor_symbol in my_hint_anwser:
                    my_delimitor_index = my_hint_anwser.find(my_delimitor_symbol)
                    my_hint_anwser = my_hint_anwser[:my_delimitor_index]
                # PS: space may not is delimitor...
                my_delimitor_symbol = ' '
                if my_delimitor_symbol in my_hint_anwser:
                    my_delimitor_index = my_hint_anwser.find(my_delimitor_symbol)
                    my_hint_anwser = my_hint_anwser[:my_delimitor_index]
                my_anwser_formated = convert_string_to_pattern(my_hint_anwser, dynamic_length=False)
                #print("my_hint_anwser:", my_hint_anwser)
                #print("my_anwser_formated:", my_anwser_formated)
                if my_anwser_formated == "[\\d][\\d][\\d][\\d]":
                    my_datetime_foramted = "%H%M"
                    if '12小時' in tmp_text:
                        my_datetime_foramted = "%I%M"

                if my_anwser_formated == "[\\d][\\d]:[\\d][\\d]":
                    my_datetime_foramted = "%H:%M"
                    if '12小時' in tmp_text:
                        my_datetime_foramted = "%I:%M"

            if not my_datetime_foramted is None:
                date_delimitor_symbol = '('
                if date_delimitor_symbol in web_datetime:
                    date_delimitor_symbol_index = web_datetime.find(date_delimitor_symbol)
                    if date_delimitor_symbol_index > 8:
                        web_datetime = web_datetime[:date_delimitor_symbol_index-1]
                date_time = datetime.strptime(web_datetime,"%Y/%m/%d %H:%M")
                #print("date_time:", date_time)
                ans = None
                try:
                    ans = date_time.strftime(my_datetime_foramted)
                except Exception as exc:
                    pass
                inferred_answer_string = ans
                #print("my_anwser:", ans)

    return inferred_answer_string

def get_answer_list_from_question_string(registrationsNewApp_div, captcha_text_div_text, config_dict=None):
    debug = create_debug_logger(config_dict)

    inferred_answer_string = None
    answer_list = []

    CONST_EXAMPLE_SYMBOL = "範例"
    CONST_INPUT_SYMBOL = "輸入"

    if captcha_text_div_text is None:
        captcha_text_div_text = ""

    # 請在下方空白處輸入引號內文字：
    # 請回答下列問題,請在下方空格輸入DELIGHT（請以半形輸入法作答，大小寫需要一模一樣）
    if inferred_answer_string is None:
        is_use_quota_message = False
        if "「" in captcha_text_div_text and "」" in captcha_text_div_text:
            # test for rule#1, it's seem very easy conflict...
            match_quota_text_items = ["空白","輸入","引號","文字"]
            is_match_quota_text = True
            for each_quota_text in match_quota_text_items:
                if not each_quota_text in captcha_text_div_text:
                    is_match_quota_text = False
            if is_match_quota_text:
                is_use_quota_message = True
        #print("is_use_quota_message:" , is_use_quota_message)
        if is_use_quota_message:
            temp_answer = find_between(captcha_text_div_text, "「", "」")
            temp_answer = temp_answer.strip()
            if len(temp_answer) > 0:
                inferred_answer_string = temp_answer
            #print("find captcha text:" , inferred_answer_string)

    # 請在下方空白處輸入括號內數字
    if inferred_answer_string is None:
        formated_html_text = captcha_text_div_text.strip()
        formated_html_text = format_quota_string(formated_html_text)
        formated_html_text = formated_html_text.replace('請輸入','輸入')

        formated_html_text = formated_html_text.replace('的','')
        formated_html_text = formated_html_text.replace('之內','內')
        formated_html_text = formated_html_text.replace('之中','中')

        formated_html_text = formated_html_text.replace('括弧','括號')
        formated_html_text = formated_html_text.replace('引號','括號')

        formated_html_text = formated_html_text.replace('括號中','括號內')

        formated_html_text = formated_html_text.replace('數字','文字')

        is_match_input_quota_text = False
        if len(formated_html_text) <= 30:
            if not '\n' in formated_html_text:
                if '【' in formated_html_text and '】' in formated_html_text:
                    is_match_input_quota_text = True

        # check target text terms.
        if is_match_input_quota_text:
            target_text_list = ["輸入","括號","文字"]
            for item in target_text_list:
                if not item in formated_html_text:
                    is_match_input_quota_text = False
                    break

        if is_match_input_quota_text:
            temp_answer = find_between(formated_html_text, "【", "】")
            temp_answer = temp_answer.strip()
            if len(temp_answer) > 0:
                temp_answer = temp_answer.replace(' ','')

                # check raw question.
                if '數字' in captcha_text_div_text:
                    temp_answer = normalize_chinese_numeric(temp_answer)

                inferred_answer_string = temp_answer

    # 請將括弧內文字轉換為阿拉伯數字
    if inferred_answer_string is None:
        formated_html_text = captcha_text_div_text.strip()
        formated_html_text = format_quota_string(formated_html_text)
        formated_html_text = formated_html_text.replace('請輸入','輸入')

        formated_html_text = formated_html_text.replace('的','')
        formated_html_text = formated_html_text.replace('之內','內')
        formated_html_text = formated_html_text.replace('之中','中')

        formated_html_text = formated_html_text.replace('括弧','括號')
        formated_html_text = formated_html_text.replace('引號','括號')

        formated_html_text = formated_html_text.replace('括號中','括號內')

        formated_html_text = formated_html_text.replace('修改','轉換')
        formated_html_text = formated_html_text.replace('調整','轉換')
        formated_html_text = formated_html_text.replace('改變','轉換')
        formated_html_text = formated_html_text.replace('改為','轉換')
        formated_html_text = formated_html_text.replace('置換','轉換')
        formated_html_text = formated_html_text.replace('換成','轉換')

        is_match_input_quota_text = False
        if len(formated_html_text) <= 30:
            debug.log("formated_html_text:", formated_html_text)
            if not '\n' in formated_html_text:
                if '【' in formated_html_text and '】' in formated_html_text:
                    is_match_input_quota_text = True

        # check target text terms.
        if is_match_input_quota_text:
            target_text_list = ["轉換","數字","文字"]
            for item in target_text_list:
                if not item in formated_html_text:
                    is_match_input_quota_text = False
                    break

        if is_match_input_quota_text:
            temp_answer = find_between(formated_html_text, "【", "】")
            temp_answer = temp_answer.strip()
            if len(temp_answer) > 0:
                temp_answer = temp_answer.replace(' ','')
                temp_answer = normalize_chinese_numeric(temp_answer)
                inferred_answer_string = temp_answer

    if inferred_answer_string is None:
        is_use_quota_message = False
        if "【" in captcha_text_div_text and "】" in captcha_text_div_text:
            if '下' in captcha_text_div_text and '空' in captcha_text_div_text and CONST_INPUT_SYMBOL in captcha_text_div_text and '引號' in captcha_text_div_text and '字' in captcha_text_div_text:
                is_use_quota_message = True
            if '半形' in captcha_text_div_text and CONST_INPUT_SYMBOL in captcha_text_div_text and '引號' in captcha_text_div_text and '字' in captcha_text_div_text:
                is_use_quota_message = True
        #print("is_use_quota_message:" , is_use_quota_message)
        if is_use_quota_message:
            inferred_answer_string = find_between(captcha_text_div_text, "【", "】")
            inferred_answer_string = inferred_answer_string.strip()
            #print("find captcha text:" , inferred_answer_string)

    # parse '演出日期'
    if inferred_answer_string is None:
        inferred_answer_string = get_answer_string_from_web_date(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, registrationsNewApp_div, captcha_text_div_text, config_dict)

    # parse '演出時間'
    if inferred_answer_string is None:
        inferred_answer_string = get_answer_string_from_web_time(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, registrationsNewApp_div, captcha_text_div_text, config_dict)

    # name of event.
    if inferred_answer_string is None:
        if "name of event" in captcha_text_div_text:
            if '(' in captcha_text_div_text and ')' in captcha_text_div_text and 'ans:' in captcha_text_div_text.lower():
                target_symbol = "("
                star_index = captcha_text_div_text.find(target_symbol)
                target_symbol = ":"
                star_index = captcha_text_div_text.find(target_symbol, star_index)
                target_symbol = ")"
                end_index = captcha_text_div_text.find(target_symbol, star_index)
                inferred_answer_string = captcha_text_div_text[star_index+1:end_index]
                #print("inferred_answer_string:", inferred_answer_string)

    # 二題式，組合問題。
    is_combine_two_question = False
    if "第一題" in captcha_text_div_text and "第二題" in captcha_text_div_text:
        is_combine_two_question = True
    if "Q1." in captcha_text_div_text and "Q2." in captcha_text_div_text:
        if "二題" in captcha_text_div_text:
            is_combine_two_question = True
        if "2題" in captcha_text_div_text:
            is_combine_two_question = True
    if "Q1:" in captcha_text_div_text and "Q2:" in captcha_text_div_text:
        if "二題" in captcha_text_div_text:
            is_combine_two_question = True
        if "2題" in captcha_text_div_text:
            is_combine_two_question = True
    if "Q1 " in captcha_text_div_text and "Q2 " in captcha_text_div_text:
        if "二題" in captcha_text_div_text:
            is_combine_two_question = True
        if "2題" in captcha_text_div_text:
            is_combine_two_question = True
    if is_combine_two_question:
        inferred_answer_string = None
    #print("is_combine_two_question:", is_combine_two_question)

    # still no answer.
    if inferred_answer_string is None:
        if not is_combine_two_question:
            answer_list = get_answer_list_by_question(CONST_EXAMPLE_SYMBOL, CONST_INPUT_SYMBOL, captcha_text_div_text, config_dict)
            debug.log("guess answer list:", answer_list)
        else:
            debug.log("skip to guess answer because of combine question...")

    else:
        debug.log("got an inferred_answer_string:", inferred_answer_string)
        answer_list = [inferred_answer_string]

    return answer_list

def kktix_get_registerStatus(event_code):
    html_result = None

    url = "https://kktix.com/g/events/%s/register_info" % (event_code)
    #print('event_code:',event_code)
    #print("url:", url)

    headers = {"Accept-Language": "zh-TW,zh;q=0.5", 'User-Agent': USER_AGENT}
    try:
        html_result = requests.get(url , headers=headers, timeout=0.7, allow_redirects=False)
    except Exception as exc:
        html_result = None
        print("send reg_info request fail:")
        print(exc)

    registerStatus = ""
    if not html_result is None:
        status_code = html_result.status_code
        #print("status_code:",status_code)
        if status_code == 200:
            html_text = html_result.text
            #print("html_text:", html_text)
            try:
                jsLoads = json.loads(html_text)
                if 'inventory' in jsLoads:
                    if 'registerStatus' in jsLoads['inventory']:
                        registerStatus = jsLoads['inventory']['registerStatus']
            except Exception as exc:
                print("load reg_info json fail:")
                print(exc)
                pass

    #print("registerStatus:", registerStatus)
    return registerStatus

def url_hostname(url):
    """Lowercase hostname of a URL ("" if none); a bare "host/path" is accepted."""
    # Browsers read a backslash as a slash, urlsplit does not.
    text = str(url or "").strip().replace("\\", "/")
    if not re.match(r"(?:[A-Za-z][A-Za-z0-9+.-]*:)?//", text):
        text = "//" + text
    try:
        return urllib.parse.urlsplit(text).hostname or ""
    except ValueError:
        return ""


def is_site_url(url, *domains):
    """True when the URL's host is one of these domains or a subdomain of one.

    Use this instead of `"kktix.com" in url`, which is also true for
    kktix.com.example.net and for a domain that appears in the query string.
    """
    host = url_hostname(url)
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def is_site_or_queue_url(url, *domains):
    """True for a page of these sites, or the Queue-it waiting room in front of one.

    The waiting room is on *.queue-it.net and names the ticket site only in its
    query string; the platform modules need to see it to track the queue.
    """
    return is_site_url(url, *domains) or (
        is_site_url(url, "queue-it.net") and any(domain in url.lower() for domain in domains))


def is_ticketmaster_url(url):
    """True for any country site: ticketmaster.sg, www.ticketmaster.com.au, ..."""
    return re.search(r"(?:^|\.)ticketmaster\.(?:com|[a-z]{2}|com?\.[a-z]{2})$", url_hostname(url)) is not None


def kktix_get_event_code(url):
    event_code = ""
    if '/registrations/new' in url:
        prefix_list = ['.com/events/','.cc/events/']
        postfix = '/registrations/new'

        for prefix in prefix_list:
            event_code = find_between(url,prefix,postfix)
            if len(event_code) > 0:
                break

    #print('event_code:',event_code)
    return event_code

def launch_maxbot(script_name="nodriver_tixcraft", filename="", homepage="", kktix_account = "", kktix_password="", window_size="", headless="", instance=""):
    cmd_argument = []
    if len(filename) > 0:
        cmd_argument.append('--input=' + filename)
    if len(instance) > 0:
        # Override instance id (e.g. second run of the same profile)
        cmd_argument.append('--instance=' + instance)
    if len(homepage) > 0:
        cmd_argument.append('--homepage=' + homepage)
    if len(kktix_account) > 0:
        cmd_argument.append('--kktix_account=' + kktix_account)
    if len(kktix_password) > 0:
        cmd_argument.append('--kktix_password=' + kktix_password)
    if len(window_size) > 0:
        cmd_argument.append('--window_size=' + window_size)
    if len(headless) > 0:
        cmd_argument.append('--headless=' + headless)

    working_dir = get_app_root()
    if hasattr(sys, 'frozen'):
        print("execute in frozen mode")
        # check platform here.
        binary_name = script_name
        if platform.system() == 'Darwin':
            print("execute MacOS python script")
        if platform.system() == 'Linux':
            print("execute linux binary")
        if platform.system() == 'Windows':
            print("execute .exe binary.")
            binary_name = script_name + '.exe'
        # Pass argv as a list (shell=False). A shell command string is split on
        # spaces, so any install path containing one truncates --input= and the
        # child exits with "unrecognized arguments" (issue #378). The binary
        # needs an absolute path: cwd= sets the child's directory but does not
        # affect how the executable itself is resolved.
        binary_path = os.path.join(working_dir, binary_name)
        subprocess.Popen([binary_path] + cmd_argument, cwd=working_dir)
    else:
        interpreter_binary = sys.executable
        print("execute in shell mode.")

        try:
            print('try', interpreter_binary)
            cmd_array = [interpreter_binary, script_name + '.py'] + cmd_argument
            s=subprocess.Popen(cmd_array, cwd=working_dir)
        except Exception as exc:
            msg=str(exc)
            print("exeption:", msg)
            pass

def parse_nodriver_result(result):
    """
    解析 NoDriver evaluate() 返回的特殊格式
    將 [['key', {'type': 'type', 'value': value}], ...] 轉換為標準 dict
    """
    # DEBUG 訊息
    debug_enabled = False  # set True to print the raw and parsed values

    if debug_enabled:
        print(f"DEBUG parse_nodriver_result: 輸入類型 {type(result)}, 長度: {len(result) if isinstance(result, (list, dict)) else 'N/A'}")
        if result is None:
            print("DEBUG parse_nodriver_result: 輸入為 None!")

    if not isinstance(result, list):
        return result

    if len(result) == 0:
        return {}

    # 檢查是否為 NoDriver 格式 [['key', {'type': 'type', 'value': value}], ...]
    if (isinstance(result[0], list) and len(result[0]) == 2 and
        isinstance(result[0][1], dict) and 'type' in result[0][1] and 'value' in result[0][1]):

        parsed = {}
        for item in result:
            if isinstance(item, list) and len(item) == 2:
                key = item[0]
                value_info = item[1]
                if isinstance(value_info, dict) and 'value' in value_info:
                    value = value_info['value']

                    # 遞迴處理巢狀結構
                    if value_info.get('type') == 'array' and isinstance(value, list):
                        if debug_enabled:
                            print(f"DEBUG: 處理陣列 {key}, 長度: {len(value)}")
                        parsed_array = []
                        for i, v in enumerate(value):
                            if debug_enabled:
                                print(f"DEBUG: 陣列元素[{i}] 類型: {type(v)}, 內容: {v}")
                            # 檢查陣列元素是否為 NoDriver 物件格式
                            if isinstance(v, dict) and v.get('type') == 'object' and 'value' in v:
                                # Dict型 NoDriver 物件格式：{'type': 'object', 'value': [['key', {'type': 'type', 'value': value}], ...]}
                                if debug_enabled:
                                    print(f"DEBUG: 陣列元素[{i}] 為 Dict 型 NoDriver 物件格式，遞迴解析")
                                parsed_result = parse_nodriver_result(v['value'])
                                parsed_array.append(parsed_result)
                                if debug_enabled:
                                    print(f"DEBUG: 解析後結果: {parsed_result}")
                            elif isinstance(v, list) and len(v) > 0:
                                if (isinstance(v[0], list) and len(v[0]) == 2 and
                                    isinstance(v[0][1], dict) and v[0][1].get('type') == 'object'):
                                    # List型 NoDriver 物件格式：[['key', {'type': 'object', 'value': [...]}], ...]
                                    if debug_enabled:
                                        print(f"DEBUG: 陣列元素[{i}] 為 List 型 NoDriver 物件格式，遞迴解析")
                                    parsed_result = parse_nodriver_result(v)
                                    parsed_array.append(parsed_result)
                                    if debug_enabled:
                                        print(f"DEBUG: 解析後結果: {parsed_result}")
                                elif isinstance(v[0], list) and len(v[0]) == 2:
                                    # 其他格式的 NoDriver 資料
                                    if debug_enabled:
                                        print(f"DEBUG: 陣列元素[{i}] 為其他 NoDriver 格式，遞迴解析")
                                    parsed_array.append(parse_nodriver_result(v))
                                else:
                                    if debug_enabled:
                                        print(f"DEBUG: 陣列元素[{i}] 為普通陣列，直接使用")
                                    parsed_array.append(v)
                            else:
                                if debug_enabled:
                                    print(f"DEBUG: 陣列元素[{i}] 為非陣列，直接使用")
                                parsed_array.append(v)
                        parsed[key] = parsed_array
                        if debug_enabled:
                            print(f"DEBUG: 陣列 {key} 最終結果: {parsed[key]}")
                    elif value_info.get('type') == 'object' and isinstance(value, list):
                        parsed[key] = parse_nodriver_result(value)
                    else:
                        parsed[key] = value
        return parsed

    # 若不是標準格式，原樣返回
    return result

def get_token():
    return str(uuid.uuid4().hex)

# =============================================================================
# Discord Webhook Functions (specs/009-discord-webhook)
# =============================================================================

def build_discord_message(stage: str, platform_name: str, custom_message: str = None) -> dict:
    """
    Build Discord webhook message payload based on stage and platform.

    Args:
        stage: Notification stage ("ticket" or "order")
        platform_name: Platform name (e.g., "TixCraft", "iBon")
        custom_message: User-defined message text; if non-empty, overrides default.

    Returns:
        dict: Discord Webhook payload with content and username
    """
    if custom_message:
        return {"content": custom_message, "username": "Tickets Hunter"}

    if not platform_name:
        platform_name = "Unknown"

    if stage == "ticket":
        message = f"[{platform_name}] found ticket! Please check your computer"
    elif stage == "order":
        message = f"[{platform_name}] order success! Please checkout and pay ASAP"
    else:
        message = f"[{platform_name}] notification"

    return {
        "content": message,
        "username": "Tickets Hunter"
    }


def send_discord_webhook(
    webhook_url: str,
    stage: str,
    platform_name: str,
    timeout: float = 3.0,
    verbose: bool = False,
    custom_message: str = None
) -> bool:
    """
    Send Discord Webhook notification (synchronous).

    This function blocks until the request completes or times out.
    Use send_discord_webhook_async() for non-blocking calls.

    Args:
        webhook_url: Discord Webhook URL
        stage: Notification stage ("ticket" or "order")
        platform_name: Platform name (e.g., "TixCraft", "iBon")
        timeout: Request timeout in seconds, default 3.0
        verbose: Whether to print error messages
        custom_message: User-defined message text; if non-empty, overrides default.

    Returns:
        bool: True if sent successfully, False otherwise
    """
    # Skip if URL is empty or None
    if not webhook_url:
        return False

    debug = DebugLogger(enabled=verbose)
    try:
        payload = build_discord_message(stage, platform_name, custom_message=custom_message)
        response = requests.post(
            webhook_url,
            json=payload,
            timeout=timeout
        )
        # Discord returns 204 No Content on success
        return response.status_code in (200, 204)
    except (requests.RequestException, ValueError) as exc:
        safe_msg = str(exc).replace(webhook_url, "***") if webhook_url else str(exc)
        debug.log(f"[Discord Webhook] Send failed: {safe_msg}")
        return False


def send_discord_webhook_async(
    webhook_url: str,
    stage: str,
    platform_name: str,
    timeout: float = 3.0,
    verbose: bool = False,
    custom_message: str = None
) -> None:
    """
    Send Discord Webhook notification asynchronously.

    Uses a daemon thread to send without blocking the main flow.
    Failures are handled silently without raising exceptions.

    Args:
        webhook_url: Discord Webhook URL
        stage: Notification stage ("ticket" or "order")
        platform_name: Platform name (e.g., "TixCraft", "iBon")
        timeout: Request timeout in seconds, default 3.0
        verbose: Whether to print error messages
        custom_message: User-defined message text; if non-empty, overrides default.
    """
    # Skip if URL is empty or None
    if not webhook_url:
        return

    thread = threading.Thread(
        target=send_discord_webhook,
        args=(webhook_url, stage, platform_name),
        kwargs={"timeout": timeout, "verbose": verbose, "custom_message": custom_message},
        daemon=True
    )
    thread.start()


def build_telegram_message(stage: str, platform_name: str, custom_message: str = None) -> str:
    """
    Build Telegram notification message text based on stage and platform.

    Args:
        stage: Notification stage ("ticket" or "order")
        platform_name: Platform name (e.g., "TixCraft", "iBon")
        custom_message: User-defined message text; if non-empty, overrides default.

    Returns:
        str: Message text
    """
    if custom_message:
        return custom_message

    if not platform_name:
        platform_name = "Unknown"

    if stage == "ticket":
        message = f"[{platform_name}] found ticket! Please check your computer"
    elif stage == "order":
        message = f"[{platform_name}] order success! Please checkout and pay ASAP"
    else:
        message = f"[{platform_name}] notification"

    return message


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    stage: str,
    platform_name: str,
    timeout: float = 3.0,
    verbose: bool = False,
    custom_message: str = None
) -> bool:
    """
    Send Telegram Bot notification (synchronous).

    Args:
        bot_token: Telegram Bot API token
        chat_id: Comma-separated Telegram chat IDs (e.g., "123,456")
        stage: Notification stage ("ticket" or "order")
        platform_name: Platform name (e.g., "TixCraft", "iBon")
        timeout: Request timeout in seconds, default 3.0
        verbose: Whether to print error messages
        custom_message: User-defined message text; if non-empty, overrides default.

    Returns:
        bool: True if sent to at least one chat successfully, False otherwise
    """
    if not bot_token or not chat_id:
        return False

    chat_ids = [cid.strip() for cid in chat_id.split(",") if cid.strip()]
    if not chat_ids:
        return False

    text = build_telegram_message(stage, platform_name, custom_message=custom_message)
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    debug = DebugLogger(enabled=verbose)
    any_success = False
    for cid in chat_ids:
        try:
            payload = {"chat_id": cid, "text": text}
            response = requests.post(url, json=payload, timeout=timeout)
            result = response.json()
            if response.status_code == 200 and result.get("ok", False):
                any_success = True
            else:
                desc = result.get("description", "HTTP %d" % response.status_code)
                debug.log(f"[Telegram] Send to {cid} failed: {desc}")
        except (requests.RequestException, ValueError) as exc:
            safe_msg = str(exc).replace(bot_token, "***") if bot_token else str(exc)
            debug.log(f"[Telegram] Send to {cid} failed: {safe_msg}")
    return any_success


def send_telegram_message_async(
    bot_token: str,
    chat_id: str,
    stage: str,
    platform_name: str,
    timeout: float = 3.0,
    verbose: bool = False,
    custom_message: str = None
) -> None:
    """
    Send Telegram Bot notification asynchronously.

    Uses a daemon thread to send without blocking the main flow.

    Args:
        bot_token: Telegram Bot API token
        chat_id: Comma-separated Telegram chat IDs (e.g., "123,456")
        stage: Notification stage ("ticket" or "order")
        platform_name: Platform name (e.g., "TixCraft", "iBon")
        timeout: Request timeout in seconds, default 3.0
        verbose: Whether to print error messages
        custom_message: User-defined message text; if non-empty, overrides default.
    """
    if not bot_token or not chat_id:
        return

    thread = threading.Thread(
        target=send_telegram_message,
        args=(bot_token, chat_id, stage, platform_name),
        kwargs={"timeout": timeout, "verbose": verbose, "custom_message": custom_message},
        daemon=True
    )
    thread.start()


# Cloudflare Turnstile template paths
def get_cf_template_paths() -> list:
    """
    Get list of Cloudflare Turnstile template image paths for verify_cf().

    Templates are tried in order - first successful match is used.
    All templates should be 111x73 pixels with checkbox centered.

    Returns:
        list: List of absolute paths to template images
    """
    script_dir = os.path.dirname(os.path.abspath(__file__))
    assets_dir = os.path.join(script_dir, "assets")

    # Templates in priority order
    template_files = [
        "cf_template_default.png",          # 預設模板
        "cf_template_ibon.png",             # ibon 專用
    ]

    templates = []
    for filename in template_files:
        path = os.path.join(assets_dir, filename)
        if os.path.exists(path):
            templates.append(path)

    return templates


async def verify_cf_with_templates(tab, templates: list = None, show_debug: bool = False) -> bool:
    """
    Try to verify Cloudflare Turnstile using multiple templates.

    Order:
    1. Built-in template (English) - try first
    2. Custom templates in order

    Args:
        tab: nodriver tab object
        templates: List of template paths (uses default if None)
        show_debug: Whether to print debug messages

    Returns:
        bool: True if verification succeeded with any template
    """
    # Step 1: Try built-in template first (English version)
    try:
        if show_debug:
            print("[CF] Trying built-in template...")
        await tab.verify_cf(flash=show_debug)
        if show_debug:
            print("[CF] Success with built-in template")
        return True
    except Exception as exc:
        if show_debug:
            print(f"[CF] Built-in template failed: {exc}")

    # Step 2: Try custom templates
    if templates is None:
        templates = get_cf_template_paths()

    if not templates:
        if show_debug:
            print("[CF] No custom templates found")
        return False

    for template_path in templates:
        try:
            template_name = os.path.basename(template_path)
            if show_debug:
                print(f"[CF] Trying template: {template_name}")

            await tab.verify_cf(template_image=template_path, flash=show_debug)

            if show_debug:
                print(f"[CF] Success with template: {template_name}")
            return True

        except Exception as exc:
            if show_debug:
                print(f"[CF] Template {template_name} failed: {exc}")
            continue

    if show_debug:
        print("[CF] All templates failed")
    return False


# ============================================================
# ibon live.map - skip area selection page (fast-path)
# ============================================================

IBON_LIVEMAP_CDN_BASE = "https://qwareticket-asysimg.azureedge.net/QWARE_TICKET/images/Temp"
IBON_ORDER_BASE_URL = "https://orders.ibon.com.tw/application/UTK02/"


def ibon_fetch_and_parse_livemap(performance_id, debug=None):
    """Fetch ibon live.map from Azure CDN and parse area data.

    Returns list of area dicts or empty list on failure.
    Each dict: page_name, performance_id, area_id, group_id,
               area_name, price (int), remaining (int).
    """
    areas = []
    url = f"{IBON_LIVEMAP_CDN_BASE}/{performance_id}/1_{performance_id}_live.map"

    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=3)
        if resp.status_code != 200:
            if debug:
                debug.log(f"[IBON LIVEMAP] HTTP {resp.status_code} for {performance_id}")
            return areas
        resp.encoding = 'utf-8'
        content = resp.text
    except Exception as exc:
        if debug:
            debug.log(f"[IBON LIVEMAP] Request failed: {exc}")
        return areas

    send_pattern = r"Send\('(\d+)',\s*'([^']+)',\s*'([^']+)',\s*'([^']*)'\)"
    title_pattern = r'title="[^:]+:([^"]*?)\s+\u7968\u50f9[\uff1a:]([^\s]+)\s+\u5c1a\u9918[\uff1a:](\d+)"'

    for area_match in re.finditer(r'<area[^>]+>', content):
        area_html = area_match.group()
        send_match = re.search(send_pattern, area_html)
        title_match = re.search(title_pattern, area_html)
        if send_match and title_match:
            try:
                price_str = title_match.group(2).replace(',', '')
                price = int(price_str)
                remaining = int(title_match.group(3))
            except (ValueError, IndexError):
                continue

            areas.append({
                'page_name': send_match.group(1),
                'performance_id': send_match.group(2),
                'area_id': send_match.group(3),
                'group_id': send_match.group(4),
                'area_name': title_match.group(1).strip(),
                'price': price,
                'remaining': remaining,
            })

    if debug:
        debug.log(f"[IBON LIVEMAP] Parsed {len(areas)} areas for {performance_id}")

    return areas


def ibon_livemap_select_area(livemap_areas, config_dict, area_keyword_item, debug=None):
    """Select best area from live.map data based on config filters.

    Applies: remaining >= ticket_number, keyword_exclude, keyword match,
    then auto_select_mode (top/bottom/center/random).

    Returns selected area dict or None.
    """
    ticket_number = config_dict["ticket_number"]
    auto_select_mode = config_dict["area_auto_select"]["mode"]

    matched = []
    for area in livemap_areas:
        area_label = f"{area['area_name']} | price={area['price']} | remaining={area['remaining']}"

        if area['remaining'] < ticket_number:
            if debug:
                debug.log(f"[IBON LIVEMAP] {area_label} -> skip: insufficient (need {ticket_number})")
            continue

        row_text = area['area_name'] + ' ' + str(area['price'])

        if reset_row_text_if_match_keyword_exclude(config_dict, row_text):
            if debug:
                debug.log(f"[IBON LIVEMAP] {area_label} -> skip: excluded by keyword")
            continue

        if area_keyword_item and len(area_keyword_item) > 0:
            keyword_clean = area_keyword_item.strip()
            if keyword_clean.startswith('"') and keyword_clean.endswith('"'):
                keyword_clean = keyword_clean[1:-1]

            sub_keywords = [kw.strip() for kw in keyword_clean.split(' ') if kw.strip()]
            if not all(sub_kw in row_text for sub_kw in sub_keywords):
                if debug:
                    debug.log(f"[IBON LIVEMAP] {area_label} -> skip: keyword mismatch (need: {keyword_clean})")
                continue

        if debug:
            debug.log(f"[IBON LIVEMAP] {area_label} -> MATCHED")
        matched.append(area)

    return get_target_item_from_matched_list(matched, auto_select_mode)


def ibon_build_skip_url(area_dict):
    """Build ibon direct navigation URL from live.map area data.

    Two patterns based on page_name:
      != '0205' -> UTK{page_name}_.aspx?...
      == '0205' -> UTK0201_001.aspx?...
    """
    page_name = area_dict['page_name']
    perf_id = area_dict['performance_id']
    area_id = area_dict['area_id']
    group_id = area_dict['group_id']

    if page_name != '0205':
        path = f"UTK{page_name}_.aspx?PERFORMANCE_ID={perf_id}&GROUP_ID={group_id}&PERFORMANCE_PRICE_AREA_ID={area_id}"
    else:
        path = f"UTK0201_001.aspx?PERFORMANCE_ID={perf_id}&GROUP_ID={group_id}&PERFORMANCE_PRICE_AREA_ID={area_id}"

    return IBON_ORDER_BASE_URL + path
