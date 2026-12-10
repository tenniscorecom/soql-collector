"""レポート管理表（Excel）の読み取りテスト。

comken の ``Excel`` で読むので、実ファイルと同じ配置（``PY_管理表`` シート +
テーブル ``PY_T_ReportEntry``）を openpyxl で組み立てる。
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from src.fetch.models import ReportRecord, RowCheck
from src.master import (
    UNKNOWN_MARK,
    MasterEntry,
    _is_enabled,
    filter_survey_targets,
    format_uses_rpa,
    read_master,
    report_format_warning,
)
from src.row_check_status import ROW_CHECK_OVER, ROW_CHECK_UNDER
from src.row_size import decide_row_size
from src.soql_builder import build_soql

DOMAIN = "https://example--sandbox.sandbox.my.salesforce.com/lightning/r/Report"


def _build_master(path: Path, rows: list[dict]) -> None:
    """テスト用の管理表 xlsx を作る（``PY_管理表`` シート + テーブル）。"""
    workbook = Workbook()
    # デフォルトで作られるアクティブシートを消す
    active = workbook.active
    if active is not None:
        workbook.remove(active)
    sheet = workbook.create_sheet("PY_管理表")
    headers = [
        "ID",
        "グループ名",
        "担当者",
        "概要",
        "Salesforce URL",
        "保存先",
        "有効",
        "0件あり",
        "備考",
    ]
    # 「調査」列は任意。 行のどれかが「調査」を持つときだけ、 列を足す
    if any("調査" in row for row in rows):
        headers.append("調査")
    # 「2000件超」列も任意。 同じ様に、 行のどれかが持つときだけ足す
    if any("2000件超" in row for row in rows):
        headers.append("2000件超")
    # 「集計形式」列も任意。 同じ様に、 行のどれかが持つときだけ足す
    if any("集計形式" in row for row in rows):
        headers.append("集計形式")
    # 「RPA使用」列も任意。 同じ様に、 行のどれかが持つときだけ足す
    if any("RPA使用" in row for row in rows):
        headers.append("RPA使用")
    sheet.append(headers)
    for row in rows:
        sheet.append([row.get(col, "") for col in headers])
    table_ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"
    table = Table(displayName="PY_T_ReportEntry", ref=table_ref)
    table.tableStyleInfo = TableStyleInfo(
        name="TableStyleMedium2",
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=True,
        showColumnStripes=False,
    )
    sheet.add_table(table)
    workbook.save(path)


def test_read_master_basic(tmp_path: Path) -> None:
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {
                "ID": "1001",
                "概要": "顧客一覧",
                "Salesforce URL": f"{DOMAIN}/00O5g00000ABCDE/view",
                "有効": "○",
            },
            {
                "ID": "1002",
                "概要": "売上実績",
                "Salesforce URL": f"{DOMAIN}/00O5g00000FGHIJ/view",
                "有効": "×",
            },
        ],
    )

    entries = read_master(path)

    assert entries == [
        MasterEntry(
            key="1001", summary="顧客一覧", url=f"{DOMAIN}/00O5g00000ABCDE/view", enabled=True
        ),
        MasterEntry(
            key="1002", summary="売上実績", url=f"{DOMAIN}/00O5g00000FGHIJ/view", enabled=False
        ),
    ]


def test_read_master_blank_rows_skipped(tmp_path: Path) -> None:
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": "1001", "Salesforce URL": f"{DOMAIN}/00O5g00000ABCDE/view", "有効": "○"},
            {"ID": "", "Salesforce URL": "", "有効": ""},
            {"ID": "1002", "Salesforce URL": f"{DOMAIN}/00O5g00000FGHIJ/view", "有効": "×"},
        ],
    )

    entries = read_master(path)

    assert [entry.key for entry in entries] == ["1001", "1002"]


def test_read_master_enabled_variants(tmp_path: Path) -> None:
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": "1", "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view", "有効": "○"},
            {"ID": "2", "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view", "有効": "×"},
            {"ID": "3", "Salesforce URL": f"{DOMAIN}/00O5g00000CCCCC/view", "有効": "有効"},
            {"ID": "4", "Salesforce URL": f"{DOMAIN}/00O5g00000DDDDD/view", "有効": "はい"},
            {"ID": "5", "Salesforce URL": f"{DOMAIN}/00O5g00000EEEEE/view", "有効": ""},
        ],
    )

    entries = read_master(path)

    assert [entry.enabled for entry in entries] == [True, False, True, True, False]


def test_filter_survey_targets_drops_disabled(tmp_path: Path) -> None:
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": "1", "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view", "有効": "○"},
            {"ID": "2", "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view", "有効": "×"},
        ],
    )

    targets = filter_survey_targets(read_master(path))
    assert [entry.key for entry in targets] == ["1"]


def test_master_without_survey_column_targets_every_enabled_row(tmp_path: Path) -> None:
    """「調査」列が無い管理表は、 今までどおり「有効」だけで決まる。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": "1", "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view", "有効": "○"},
            {"ID": "2", "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view", "有効": "×"},
        ],
    )

    entries = read_master(path)

    assert [entry.survey for entry in entries] == [True, True]
    assert [entry.key for entry in filter_survey_targets(entries)] == ["1"]


def test_survey_column_picks_which_enabled_rows_to_survey(tmp_path: Path) -> None:
    """「調査」列があれば、 「有効」のうち「調査」が ○ の行だけが対象になる。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {
                "ID": "1",
                "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view",
                "有効": "○",
                "調査": "○",
            },
            {
                "ID": "2",
                "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view",
                "有効": "○",
                "調査": "",
            },
            {
                "ID": "3",
                "Salesforce URL": f"{DOMAIN}/00O5g00000CCCCC/view",
                "有効": "○",
                "調査": "×",
            },
            {
                "ID": "4",
                "Salesforce URL": f"{DOMAIN}/00O5g00000DDDDD/view",
                "有効": "×",
                "調査": "○",
            },
        ],
    )

    entries = read_master(path)

    assert [entry.survey for entry in entries] == [True, False, False, True]
    # 有効でない行は、 「調査」が ○ でも対象にならない
    assert [entry.key for entry in filter_survey_targets(entries)] == ["1"]


def test_read_master_bad_url_kept_as_text(tmp_path: Path) -> None:
    """URL が壊れた行は、Excel 読み取り段階ではエラーにしない（``fetch`` 側で個別失敗）。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": "1", "Salesforce URL": "壊れたURL", "有効": "○"},
            {"ID": "2", "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view", "有効": "○"},
        ],
    )

    entries = read_master(path)

    assert entries[0].url == "壊れたURL"
    assert entries[1].url.endswith("/00O5g00000AAAAA/view")


def test_is_enabled_aligned_with_downloader() -> None:
    """``_is_enabled`` は英語の ``"true"`` と ``Salesforceレポートダウンローダー`` の
    ``_to_bool`` と同じ判定を返す。空白つき ``" ○ "`` のような表記も吸収する。
    # なぜ: 「有効」判定の仕様はダウンローダー側と1つしか持たない
    # べきで、ここの判定が違うと取れる行が食い違うため
    """
    # 真
    assert _is_enabled("○") is True
    assert _is_enabled(" ○ ") is True  #  strip して比較
    assert _is_enabled("有効") is True
    assert _is_enabled("true") is True
    assert _is_enabled("TRUE") is True
    assert _is_enabled("True") is True
    assert _is_enabled("o") is True
    assert _is_enabled("yes") is True
    assert _is_enabled("1") is True
    assert _is_enabled("on") is True
    assert _is_enabled("はい") is True

    # 偽
    assert _is_enabled("×") is False
    assert _is_enabled("") is False
    assert _is_enabled("   ") is False  # strip 後は空
    assert _is_enabled("無効") is False
    assert _is_enabled("false") is False
    assert _is_enabled("no") is False
    assert _is_enabled("0") is False


def test_read_master_handles_true_and_whitespace(tmp_path: Path) -> None:
    """``"true"`` / ``" ○ "`` （空白つき） も ``enabled=True`` で読む。
    ``test_is_enabled_aligned_with_downloader`` の挙動が ``read_master`` 全体でも
    保たれていることを確かめる。
    """
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": "1", "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view", "有効": "true"},
            {"ID": "2", "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view", "有効": " TRUE "},
            {"ID": "3", "Salesforce URL": f"{DOMAIN}/00O5g00000CCCCC/view", "有効": " ○ "},
        ],
    )

    flags = [entry.enabled for entry in read_master(path)]
    assert flags == [True, True, True]


def test_is_enabled_delegates_to_is_enabled_mark() -> None:
    """``_is_enabled`` は ``comken.core.text.is_enabled_mark`` に委譲し、
    真偽値（``bool`` / ``int``）と ``str`` の両方で同じ結果を返す。

    # なぜ: 真とみなす語の集合を comken 側に集約する変更で、
    # ``○`` / ``有効`` / ``true`` などを真、 ``×`` / ``無効`` / 空文字 / ``false``
    # などを偽とみなす判定基準が ``is_enabled_mark`` から外れていないことを
    # 保つため
    """
    from comken.core.text import is_enabled_mark

    # 真
    for value in ("○", "有効", "true", "TRUE", "o", "yes", "1", "on", "はい", " true "):
        assert _is_enabled(value) is True, value
        assert _is_enabled(value) is is_enabled_mark(value), value
    # 偽
    for value in ("×", "無効", "false", "no", "0", "いいえ", "", "   "):
        assert _is_enabled(value) is False, value
        assert _is_enabled(value) is is_enabled_mark(value), value
    # 真偽値
    assert _is_enabled(True) is True
    assert _is_enabled(False) is False
    assert _is_enabled(1) is True
    assert _is_enabled(0) is False


# ── 「2000件超」列 ───────────────────────────────────────────────────────


def test_read_master_exceeds_row_limit_column(tmp_path: Path) -> None:
    """「2000件超」列は ○ で真、 × で偽、 空なら不明（ ``None`` ） として読む。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {
                "ID": "1",
                "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view",
                "有効": "○",
                "2000件超": "○",
            },
            {
                "ID": "2",
                "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view",
                "有効": "○",
                "2000件超": "×",
            },
            {
                "ID": "3",
                "Salesforce URL": f"{DOMAIN}/00O5g00000CCCCC/view",
                "有効": "○",
                "2000件超": "",
            },
        ],
    )

    entries = read_master(path)

    assert [entry.exceeds_row_limit for entry in entries] == [True, False, None]


def test_read_master_without_exceeds_row_limit_column(tmp_path: Path) -> None:
    """「2000件超」列が無い管理表では、 全部 不明（ ``None`` ） として読む。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": "1", "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view", "有効": "○"},
            {"ID": "2", "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view", "有効": "×"},
        ],
    )

    entries = read_master(path)

    assert [entry.exceeds_row_limit for entry in entries] == [None, None]


def test_read_master_exceeds_row_limit_uses_same_words_as_enabled(tmp_path: Path) -> None:
    """「2000件超」列の判定は 「有効」列と同じ語集合（ ``is_enabled_mark`` ） を使う。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {
                "ID": "1",
                "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view",
                "有効": "○",
                "2000件超": "true",
            },
            {
                "ID": "2",
                "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view",
                "有効": "○",
                "2000件超": "いいえ",
            },
        ],
    )

    entries = read_master(path)

    assert [entry.exceeds_row_limit for entry in entries] == [True, False]


def test_read_master_exceeds_row_limit_unknown_mark(tmp_path: Path) -> None:
    """「2000件超」列の「不明」は、 空欄と同じ扱い（ ``None`` ） として読む。

    前後の空白は无视する。 「○」 / 「×」 / 空欄の扱いは変えない。
    """
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {
                "ID": "1",
                "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view",
                "有効": "○",
                "2000件超": UNKNOWN_MARK,
            },
            {
                "ID": "2",
                "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view",
                "有効": "○",
                "2000件超": f" {UNKNOWN_MARK} ",
            },
            {
                "ID": "3",
                "Salesforce URL": f"{DOMAIN}/00O5g00000CCCCC/view",
                "有効": "○",
                "2000件超": "○",
            },
            {
                "ID": "4",
                "Salesforce URL": f"{DOMAIN}/00O5g00000DDDDD/view",
                "有効": "○",
                "2000件超": "×",
            },
            {
                "ID": "5",
                "Salesforce URL": f"{DOMAIN}/00O5g00000EEEEE/view",
                "有効": "○",
                "2000件超": "",
            },
        ],
    )

    entries = read_master(path)

    assert [entry.exceeds_row_limit for entry in entries] == [None, None, True, False, None]


def _record_for_fetch_method(
    exceeds_row_limit: bool | None,
    row_check: RowCheck,
) -> ReportRecord:
    """取り方（ Bulk / 通常 SOQL ）だけを見るための最小限の record を作る。"""
    column_map = [
        {
            "列キー": "Name",
            "表示名": "Name",
            "所属オブジェクト": "Opportunity",
            "対応フィールドAPI名": "Name",
            "型": "string",
            "参照先オブジェクト": "",
            "リレーション名": "",
            "備考": "",
        }
    ]
    return ReportRecord(
        key="1001",
        summary="テスト",
        report_id="00O000000000001",
        url=f"{DOMAIN}/00O000000000001/view",
        main_object="Opportunity",
        report={
            "reportMetadata": {
                "reportType": {"type": "Opportunity"},
                "reportFormat": "TABULAR",
                "detailColumns": ["Name"],
            },
            "reportExtendedMetadata": {},
        },
        objects={},
        relations=(),
        column_map=column_map,
        warnings=(),
        row_check=row_check,
        exceeds_row_limit=exceeds_row_limit,
    )


def test_unknown_mark_decides_fetch_method_like_missing_column(tmp_path: Path) -> None:
    """「不明」は、 列が無い管理表と同じ判定になる。

    サンドボックスの 2000 行チェックが「超えていない」で 50 件なら通常 SOQL、
    「超えている」なら Bulk。 取り方（ Bulk / 通常 SOQL ） まで確かめる。

    # なぜ: 「不明」は「2000 件以下だと分かっている」（ × ） ではない。
    分からないことは、 列が無いときと同じ扱いにしたい
    """
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {
                "ID": "1",
                "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view",
                "有効": "○",
                "2000件超": UNKNOWN_MARK,
            }
        ],
    )

    entries = read_master(path)
    exceeds = entries[0].exceeds_row_limit
    under = RowCheck(status=ROW_CHECK_UNDER, rows=50, reason=None)
    over = RowCheck(status=ROW_CHECK_OVER, rows=None, reason=None)

    # 「不明」は、 列が無いとき（ ``None`` ） と同じ件数判定・取り方になる
    for row_check in (under, over):
        assert decide_row_size(exceeds, row_check) == decide_row_size(None, row_check)
        unknown_draft = build_soql(_record_for_fetch_method(exceeds, row_check))
        no_column_draft = build_soql(_record_for_fetch_method(None, row_check))
        assert unknown_draft.use_bulk == no_column_draft.use_bulk

    # 50 件なら通常 SOQL、 2000 件超なら Bulk
    assert build_soql(_record_for_fetch_method(exceeds, under)).use_bulk is False
    assert build_soql(_record_for_fetch_method(exceeds, over)).use_bulk is True


# ── 「集計形式」列 ───────────────────────────────────────────────────────


def test_read_master_report_format_column(tmp_path: Path) -> None:
    """「集計形式」列は 「サマリー」/「マトリックス」/「無し」 をそのまま読む。

    空欄は 記入なし（ ``None`` ） として読む。
    """
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {
                "ID": "1",
                "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view",
                "有効": "○",
                "集計形式": "サマリー",
            },
            {
                "ID": "2",
                "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view",
                "有効": "○",
                "集計形式": "マトリックス",
            },
            {
                "ID": "3",
                "Salesforce URL": f"{DOMAIN}/00O5g00000CCCCC/view",
                "有効": "○",
                "集計形式": "無し",
            },
            {
                "ID": "4",
                "Salesforce URL": f"{DOMAIN}/00O5g00000DDDDD/view",
                "有効": "○",
                "集計形式": "",
            },
        ],
    )

    entries = read_master(path)

    assert [entry.report_format for entry in entries] == [
        "サマリー",
        "マトリックス",
        "無し",
        None,
    ]


def test_read_master_without_report_format_column(tmp_path: Path) -> None:
    """「集計形式」列が無い管理表では、 全部 記入なし（ ``None`` ） として読む。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": "1", "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view", "有効": "○"},
            {"ID": "2", "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view", "有効": "×"},
        ],
    )

    entries = read_master(path)

    assert [entry.report_format for entry in entries] == [None, None]


def test_read_master_report_format_invalid_value_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """想定外の値は 記入なし（ ``None`` ） にして WARNING を 1 件出す。 行は捨てない。

    # なぜ: 管理表は人が書くところなので、 書き間違いがあっても処理は止めない。
    管理番号と値を出して、 直せるようにする
    """
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {
                "ID": "1",
                "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view",
                "有効": "○",
                "集計形式": "サマリー",
            },
            {
                "ID": "2",
                "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view",
                "有効": "○",
                "集計形式": "SUMMARY",
            },
        ],
    )

    with caplog.at_level(logging.WARNING, logger="src.master"):
        entries = read_master(path)

    # 該当の行だけ 記入なし。 ほかは行ごと残る
    assert [entry.report_format for entry in entries] == ["サマリー", None]
    assert [entry.key for entry in entries] == ["1", "2"]
    assert "集計形式" in caplog.text
    assert "管理番号=2" in caplog.text
    assert "SUMMARY" in caplog.text


def test_report_format_warning_on_mismatch() -> None:
    """管理表の値と レポートの reportFormat が食い違えば 警告 1 件分の文言を返す。"""
    assert (
        report_format_warning("サマリー", "TABULAR")
        == "管理表の集計形式は サマリー だが、レポートは TABULAR"
    )


def test_report_format_warning_not_shown_when_matched() -> None:
    """対応する組み合わせなら 警告しない。"""
    assert report_format_warning("サマリー", "SUMMARY") is None
    assert report_format_warning("マトリックス", "MATRIX") is None
    assert report_format_warning("無し", "TABULAR") is None


def test_report_format_warning_not_shown_when_one_side_is_missing() -> None:
    """どちらか 無ければ 警告しない。"""
    assert report_format_warning(None, "TABULAR") is None
    assert report_format_warning("サマリー", None) is None
    assert report_format_warning("サマリー", "") is None


def test_report_format_warning_on_unknown_report_format() -> None:
    """レポートの形式が対応に無い値（ MULTI_BLOCK など ） でも 食い違いとして警告する。"""
    assert (
        report_format_warning("無し", "MULTI_BLOCK")
        == "管理表の集計形式は 無し だが、レポートは MULTI_BLOCK"
    )


# ── 「RPA使用」列 ───────────────────────────────────────────────────────


def test_read_master_uses_rpa_column(tmp_path: Path) -> None:
    """「RPA使用」列は ○ を真、 × を偽として読む。 空欄は 記入なし（ ``None`` ）。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {
                "ID": "1",
                "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view",
                "有効": "○",
                "RPA使用": "○",
            },
            {
                "ID": "2",
                "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view",
                "有効": "○",
                "RPA使用": "×",
            },
            {
                "ID": "3",
                "Salesforce URL": f"{DOMAIN}/00O5g00000CCCCC/view",
                "有効": "○",
                "RPA使用": "",
            },
        ],
    )

    entries = read_master(path)

    assert [entry.uses_rpa for entry in entries] == [True, False, None]


def test_read_master_without_uses_rpa_column(tmp_path: Path) -> None:
    """「RPA使用」列が無い管理表では、 全部 記入なし（ ``None`` ） として読む。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": "1", "Salesforce URL": f"{DOMAIN}/00O5g00000AAAAA/view", "有効": "○"},
            {"ID": "2", "Salesforce URL": f"{DOMAIN}/00O5g00000BBBBB/view", "有効": "×"},
        ],
    )

    entries = read_master(path)

    assert [entry.uses_rpa for entry in entries] == [None, None]


def test_format_uses_rpa_marks() -> None:
    """出力の表記は ○ / × / (未記入) 。"""
    assert format_uses_rpa(True) == "○"
    assert format_uses_rpa(False) == "×"
    assert format_uses_rpa(None) == "(未記入)"


def test_read_master_numeric_id_with_blank_row_is_not_decimal(tmp_path: Path) -> None:
    """ID が数値で入っていて、ID が空の行があっても、キーは "1001"（"1001.0" にしない）。"""
    path = tmp_path / "master.xlsx"
    _build_master(
        path,
        [
            {"ID": 1001, "概要": "顧客一覧", "Salesforce URL": f"{DOMAIN}/00O5g00000ABCDE/view"},
            {"ID": None, "概要": "ID が空の行", "有効": "○"},
            {"ID": 1002, "概要": "売上実績", "Salesforce URL": f"{DOMAIN}/00O5g00000FGHIJ/view"},
        ],
    )

    entries = read_master(path)

    assert [entry.key for entry in entries] == ["1001", "1002"]
