#!/usr/bin/env python3
#encoding=utf-8
"""Captcha OCR engine: ONNX text recognition with onnxruntime, Pillow and numpy.

Replaces the ddddocr package. Only the text classification path is kept; the
detection and slider models, and with them OpenCV, are not needed here.

Leaf module: imports nothing from this project, so settings.py may use it.

Preprocessing, CTC decoding and the two builtin models under ocr_models/ come
from ddddocr 1.5.6 (https://github.com/sml2h3/ddddocr, MIT License); see
ocr_models/LICENSE. Output is character-for-character the same as ddddocr
1.5.6 for the same image and model.
"""
import base64
import io
import json
import os

import numpy as np
import onnxruntime
from PIL import Image

onnxruntime.set_default_logger_severity(3)

CONST_BUILTIN_MODEL_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "ocr_models")
CONST_BUILTIN_MODEL_DEFAULT = "default"
CONST_BUILTIN_MODEL_BETA = "beta"
CONST_BUILTIN_IMAGE_HEIGHT = 64
CONST_MODEL_INPUT_NAME = "input1"

# Normalisation the models were trained with; changing any value changes
# every answer.
CONST_BUILTIN_MEAN, CONST_BUILTIN_STD = 0.5, 0.5
CONST_GRAY_MEAN, CONST_GRAY_STD = 0.456, 0.224
CONST_RGB_MEAN = (0.485, 0.456, 0.406)
CONST_RGB_STD = (0.229, 0.224, 0.225)

CONST_DIGITS = "0123456789"
CONST_LOWERCASE = "abcdefghijklmnopqrstuvwxyz"
CONST_UPPERCASE = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# Numbering kept from ddddocr so existing set_ranges(N) calls keep their meaning.
CONST_CHARSET_RANGES = {
    0: CONST_DIGITS,
    1: CONST_LOWERCASE,
    2: CONST_UPPERCASE,
    3: CONST_LOWERCASE + CONST_UPPERCASE,
    4: CONST_LOWERCASE + CONST_DIGITS,
    5: CONST_UPPERCASE + CONST_DIGITS,
    6: CONST_LOWERCASE + CONST_UPPERCASE + CONST_DIGITS,
}


def open_image(img):
    """Return a PIL image from raw bytes, a base64 string or a PIL image."""
    if isinstance(img, bytes):
        return Image.open(io.BytesIO(img))
    if isinstance(img, str):
        return Image.open(io.BytesIO(base64.b64decode(img)))
    if isinstance(img, Image.Image):
        return img.copy()
    raise TypeError("image must be bytes, a base64 str or a PIL image")


def collapse_ctc(indices, charset):
    """CTC greedy decode: drop repeats, then blanks (index 0)."""
    result = []
    last_item = 0
    for item in indices:
        if item == last_item:
            continue
        last_item = item
        if item != 0:
            result.append(charset[item])
    return "".join(result)


class CaptchaOcr(object):
    """One loaded OCR model.

    Without arguments it loads the builtin default model; beta=True loads the
    larger builtin model. import_onnx_path + charsets_path load a custom model
    in the dddd_trainer export format (custom.onnx + charsets.json).
    """

    def __init__(self, beta=False, import_onnx_path="", charsets_path=""):
        self.is_custom = import_onnx_path != ""
        self.charset_range = []
        if self.is_custom:
            graph_path = import_onnx_path
        else:
            name = CONST_BUILTIN_MODEL_BETA if beta else CONST_BUILTIN_MODEL_DEFAULT
            graph_path = os.path.join(CONST_BUILTIN_MODEL_DIR, name, "model.onnx")
            charsets_path = os.path.join(CONST_BUILTIN_MODEL_DIR, name, "charsets.json")

        with open(charsets_path, "r", encoding="utf-8") as f:
            info = json.load(f)
        self.charset = info["charset"]
        # Builtin charsets.json carries the charset only.
        self.word = info.get("word", False)
        self.resize = info.get("image", [-1, CONST_BUILTIN_IMAGE_HEIGHT])
        self.channel = info.get("channel", 1)
        self.session = onnxruntime.InferenceSession(
            graph_path, providers=["CPUExecutionProvider"])

    def set_ranges(self, charset_range):
        """Record the expected character range; classification() ignores it.

        ddddocr 1.5.6 only applied the range to its probability output, which
        this project never requested, so the calls never filtered an answer.
        The method stays so callers keep stating which characters they expect.
        """
        if isinstance(charset_range, int):
            if charset_range == 7:
                known = set(CONST_CHARSET_RANGES[6])
                chars = [c for c in self.charset if c not in known]
            else:
                chars = list(CONST_CHARSET_RANGES.get(charset_range, ""))
        elif isinstance(charset_range, str):
            chars = list(charset_range)
        else:
            raise TypeError("charset_range must be an int or a str")
        self.charset_range = chars

    def _target_size(self, image):
        width, height = self.resize
        if width != -1:
            return (width, height)
        if self.word:
            return (height, height)
        return (int(image.size[0] * (height / image.size[1])), height)

    def _preprocess(self, image):
        # Resize before the mode conversion and keep the arithmetic in this
        # order: both decide the exact float values the model sees.
        image = image.resize(self._target_size(image), Image.LANCZOS)
        image = image.convert("L" if self.channel == 1 else "RGB")
        data = np.array(image).astype(np.float32)
        data = np.expand_dims(data, axis=0) / 255.
        if not self.is_custom:
            return (data - CONST_BUILTIN_MEAN) / CONST_BUILTIN_STD
        if self.channel == 1:
            return (data - CONST_GRAY_MEAN) / CONST_GRAY_STD
        data = (data - np.array(CONST_RGB_MEAN)) / np.array(CONST_RGB_STD)
        return data[0].transpose((2, 0, 1))

    def classification(self, img):
        """Read the text in a captcha image; returns "" when nothing is read."""
        data = self._preprocess(open_image(img))
        feed = {CONST_MODEL_INPUT_NAME: np.array([data]).astype(np.float32)}
        outputs = self.session.run(None, feed)
        if self.word:
            return "".join(self.charset[item] for item in outputs[1])
        if self.is_custom:
            # Custom exports already emit the argmax indices.
            return collapse_ctc(outputs[0][0], self.charset)
        indices = np.squeeze(np.argmax(outputs[0], axis=2))
        return collapse_ctc(indices, self.charset)
