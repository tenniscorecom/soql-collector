"""オブジェクトの API 名を、そのまま貼れる Python のクラスにして書き出す。

``OUTPUT_DIR/API名.py`` に、 config.ini の ``[SURVEY] API_NAME_OBJECTS`` に書いた
オブジェクトを 1 つずつクラスにして書く。 1 項目 1 行で、 コメントに表示名と型が付く::

    class Task2:
        # タスク2（Task2__c）

        OBJECT = "Task2__c"
        LINK_KEY = "LinkKey__c"  # 連携キー（string）
        CONTACT = "Contact__c"  # 取引先責任者（reference → Contact。参照の名前は Contact__r）

使う側（タスクシンクなど）は、 このファイルを import しない。 自分の ``salesforce.py`` に
使う行だけを写す（全項目を持つと、 どれを使っているのか読めなくなるため）。

名前は API 名から機械的に作る。 クラス名は ``__c`` を外した名前（``Task2__c`` → ``Task2``）、
定数は大文字の区切り（``LinkKey__c`` → ``LINK_KEY``、 ``OwnerId`` → ``OWNER_ID``）。
名前がぶつかったら、 後から来た方の後ろに ``_C``（クラスは ``C``）を付ける。

**値はすべて ``repr()`` を通して書く。** 表示名に改行や引用符が入っていても、
コードとして実行されないようにするため（``src/report_py.py`` と同じ考え方）。
**組織の URL は書かない。**
"""

from __future__ import annotations

import keyword
import logging
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# 書き出すファイル名（``OUTPUT_DIR`` の下）
API_NAMES_PY_NAME = "API名.py"

# 定数の名前に使えない文字
_INVALID_NAME_CHARS = re.compile(r"[^0-9A-Za-z_]")
# 大文字の前で区切る位置（LinkKey → Link_Key、 URLField → URL_Field）
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
# カスタムの接尾辞（``__c``・``__pc`` など）
_CUSTOM_SUFFIX = re.compile(r"__[a-z]+$")
# 改行と制御文字。 コメントの中で改行するとコードが壊れるので空白に置き換える
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
# クラスの中で、 オブジェクト名に使う定数の名前
OBJECT_CONSTANT = "OBJECT"


def write_api_names_py(output_dir: Path, describes: Iterable[dict[str, Any]]) -> Path | None:
    """describe（API の返り値のまま）からクラスを作って書く。 1 つも無ければ書かない。"""
    text = build_api_names_py(describes)
    if text is None:
        return None
    path = output_dir / API_NAMES_PY_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    logger.info("API 名のクラスを書きました: %s", path)
    return path


def build_api_names_py(describes: Iterable[dict[str, Any]]) -> str | None:
    """ファイルの中身を返す。 describe が 1 つも無ければ ``None``。"""
    used_class_names: set[str] = set()
    classes = []
    for describe in describes:
        object_name = _text(describe.get("name"))
        if not object_name:
            continue
        class_name = _unique(_class_name(object_name), used_class_names, "C")
        classes.append(_class_text(class_name, object_name, describe))
    if not classes:
        return None
    header = (
        '"""Salesforce の API 名（soql-collector が書き出したもの。 毎回作り直す）。\n'
        "\n"
        "import しないで、 使う行だけを自分の salesforce.py に写す。\n"
        '"""\n'
    )
    return header + "\n\n" + "\n\n".join(classes)


def _class_text(class_name: str, object_name: str, describe: dict[str, Any]) -> str:
    """1 オブジェクト分のクラスを返す。"""
    label = _comment(describe.get("label"))
    lines = [
        f"class {class_name}:",
        f"    # {label}（{_comment(object_name)}）" if label else f"    # {_comment(object_name)}",
        "",
        f"    {OBJECT_CONSTANT} = {_literal(object_name)}",
    ]
    # 定数の名前の重複を見る。 OBJECT はオブジェクト名に使っているので先に入れておく
    used = {OBJECT_CONSTANT}
    fields = describe.get("fields")
    for field in fields if isinstance(fields, list) else []:
        if not isinstance(field, dict) or not _text(field.get("name")):
            continue
        name = _text(field.get("name"))
        constant = _unique(_constant_name(name), used, "_C")
        lines.append(f"    {constant} = {_literal(name)}  # {_field_comment(field)}")
    return "\n".join(lines) + "\n"


def _field_comment(field: dict[str, Any]) -> str:
    """表示名（型）。 参照項目は、 どのオブジェクトを指すかと参照の名前も書く。"""
    label = _comment(field.get("label"))
    field_type = _comment(field.get("type"))
    references = field.get("referenceTo")
    targets = (
        [_comment(x) for x in references if isinstance(x, str) and x]
        if isinstance(references, list)
        else []
    )
    relationship = _comment(field.get("relationshipName"))
    detail = field_type
    if targets:
        detail += f" → {'・'.join(targets)}"
    if relationship:
        detail += f"。参照の名前は {relationship}"
    return f"{label}（{detail}）"


def _class_name(object_name: str) -> str:
    """``Task2__c`` → ``Task2``。 クラス名に使えない文字は ``_`` にする。"""
    name = _INVALID_NAME_CHARS.sub("_", _CUSTOM_SUFFIX.sub("", object_name)) or "Object"
    return _safe_identifier(name)


def _constant_name(field_name: str) -> str:
    """``LinkKey__c`` → ``LINK_KEY``、 ``OwnerId`` → ``OWNER_ID``。"""
    base = _CUSTOM_SUFFIX.sub("", field_name)
    words = _CAMEL_BOUNDARY.sub("_", base)
    name = re.sub(r"_+", "_", _INVALID_NAME_CHARS.sub("_", words)).strip("_").upper()
    return _safe_identifier(name or "FIELD")


def _safe_identifier(name: str) -> str:
    """数字始まり・予約語は、 先頭に ``_`` を付けて Python の名前にする。"""
    if name[0].isdigit() or keyword.iskeyword(name):
        return f"_{name}"
    return name


def _unique(name: str, used: set[str], suffix: str) -> str:
    """``used`` とぶつからない名前を返し、 ``used`` に足す。"""
    candidate = name
    while candidate in used:
        candidate += suffix
    used.add(candidate)
    return candidate


def _literal(value: str) -> str:
    """Python の文字列として書く。 ほかのファイルに貼れるよう、 できるだけ二重引用符にする。"""
    text = repr(value)
    # repr が一重引用符で、 中に二重引用符もエスケープも無いときだけ、 引用符を付け替えてよい
    if text.startswith("'") and '"' not in value and "\\" not in text:
        return f'"{text[1:-1]}"'
    return text


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _comment(value: object) -> str:
    """コメントに書ける 1 行の文字にする（改行・制御文字は空白）。"""
    return _CONTROL_CHARS.sub(" ", _text(value)).strip()
