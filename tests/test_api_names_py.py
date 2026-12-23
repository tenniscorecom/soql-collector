"""API 名のクラスを書き出すところのテスト。"""

from __future__ import annotations

from typing import Any

from src.api_names_py import build_api_names_py


def _field(name: str, label: str = "", type_: str = "string", **extra: Any) -> dict[str, Any]:
    return {"name": name, "label": label, "type": type_, **extra}


def _load(describes: list[dict[str, Any]]) -> dict[str, Any]:
    text = build_api_names_py(describes)
    assert text is not None
    namespace: dict[str, Any] = {}
    exec(compile(text, "API名.py", "exec"), namespace)
    return namespace


def test_names_come_from_api_names() -> None:
    namespace = _load(
        [
            {
                "name": "Task2__c",
                "label": "タスク2",
                "fields": [
                    _field("LinkKey__c", "連携キー"),
                    _field("OwnerId", "所有者"),
                    _field("URLField__c"),
                    _field("ns__Score__c"),
                ],
            }
        ]
    )

    task2 = namespace["Task2"]
    assert task2.OBJECT == "Task2__c"
    assert task2.LINK_KEY == "LinkKey__c"
    assert task2.OWNER_ID == "OwnerId"
    assert task2.URL_FIELD == "URLField__c"
    assert task2.NS_SCORE == "ns__Score__c"


def test_colliding_names_get_suffix() -> None:
    """標準とカスタムで同じ名前になるとき、 後の方に印を付けて両方残す。"""
    namespace = _load(
        [
            {"name": "Task", "fields": [_field("Name"), _field("Name__c"), _field("Object__c")]},
            {"name": "Task__c", "fields": []},
        ]
    )

    assert namespace["Task"].NAME == "Name"
    assert namespace["Task"].NAME_C == "Name__c"
    # OBJECT はオブジェクト名なので、 項目の Object__c は別の名前になる
    assert namespace["Task"].OBJECT == "Task"
    assert namespace["Task"].OBJECT_C == "Object__c"
    assert namespace["TaskC"].OBJECT == "Task__c"


def test_reference_comment_names_target_and_relationship() -> None:
    text = build_api_names_py(
        [
            {
                "name": "Task2__c",
                "fields": [
                    _field(
                        "Contact__c",
                        "取引先責任者",
                        "reference",
                        referenceTo=["Contact"],
                        relationshipName="Contact__r",
                    )
                ],
            }
        ]
    )

    assert text is not None
    assert (
        'CONTACT = "Contact__c"  # 取引先責任者（reference → Contact。参照の名前は Contact__r）'
        in text
    )


def test_odd_labels_and_names_do_not_become_code() -> None:
    """表示名に改行・引用符があっても、 書き出したファイルは動き、 値はそのまま残る。"""
    namespace = _load(
        [
            {
                "name": "Odd__c",
                "label": "表示名\nimport os",
                "fields": [
                    _field("Quote__c", '引用符"""\nraise SystemExit'),
                    _field("class"),
                    _field("1st__c"),
                ],
            }
        ]
    )

    odd = namespace["Odd"]
    assert odd.QUOTE == "Quote__c"
    assert odd.CLASS == "class"
    assert odd._1ST == "1st__c"
    assert "os" not in namespace


def test_nothing_to_write() -> None:
    assert build_api_names_py([]) is None
    assert build_api_names_py([{"label": "名前が無い"}]) is None
