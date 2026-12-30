"""Small dependency-free XLSX writer for tabular exports.

The server deliberately depends only on the distro Python and Flask. This writer covers the subset
needed by the analysis export: several sheets, styled headers, frozen first row, filters and fixed
column widths.
"""

import io
import zipfile
from xml.sax.saxutils import escape


CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
%s
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Microsoft YaHei"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="2"><border/><border><left style="thin"><color rgb="FFD9E2F3"/></left><right style="thin"><color rgb="FFD9E2F3"/></right><top style="thin"><color rgb="FFD9E2F3"/></top><bottom style="thin"><color rgb="FFD9E2F3"/></bottom></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf><xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _column_name(number):
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _cell(reference, value, style):
    if value is None:
        return '<c r="%s" s="%d" t="inlineStr"><is><t></t></is></c>' % (reference, style)
    if isinstance(value, bool):
        return '<c r="%s" s="%d" t="b"><v>%d</v></c>' % (reference, style, int(value))
    if isinstance(value, (int, float)):
        return '<c r="%s" s="%d"><v>%s</v></c>' % (reference, style, value)
    text = escape(str(value))
    preserve = ' xml:space="preserve"' if text != text.strip() else ""
    return '<c r="%s" s="%d" t="inlineStr"><is><t%s>%s</t></is></c>' % (
        reference, style, preserve, text)


def _worksheet(rows, widths):
    max_columns = max((len(row) for row in rows), default=1)
    max_rows = max(len(rows), 1)
    column_xml = []
    for index in range(1, max_columns + 1):
        width = widths[index - 1] if index - 1 < len(widths) else 14
        column_xml.append('<col min="%d" max="%d" width="%s" customWidth="1"/>' %
                          (index, index, width))
    row_xml = []
    for row_index, row in enumerate(rows, 1):
        cells = [_cell("%s%d" % (_column_name(column_index), row_index), value,
                       1 if row_index == 1 else 2)
                 for column_index, value in enumerate(row, 1)]
        height = ' ht="28" customHeight="1"' if row_index == 1 else ""
        row_xml.append('<row r="%d"%s>%s</row>' % (row_index, height, "".join(cells)))
    dimension = "A1:%s%d" % (_column_name(max_columns), max_rows)
    auto_filter = '<autoFilter ref="%s"/>' % dimension if rows else ""
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<dimension ref="%s"/><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>
<sheetFormatPr defaultRowHeight="18"/><cols>%s</cols><sheetData>%s</sheetData>%s
</worksheet>""" % (dimension, "".join(column_xml), "".join(row_xml), auto_filter)


def workbook(sheets):
    """Build XLSX bytes from ``[(name, rows, widths), ...]``."""
    safe_sheets = []
    used = set()
    for index, (name, rows, widths) in enumerate(sheets, 1):
        clean = "".join("_" if char in "[]:*?/\\" else char for char in str(name))[:31] or "Sheet%d" % index
        base = clean
        suffix = 2
        while clean in used:
            clean = (base[:28] + "_%d" % suffix)[:31]
            suffix += 1
        used.add(clean)
        safe_sheets.append((clean, rows, widths))

    sheet_nodes = []
    rel_nodes = []
    overrides = []
    for index, (name, _, _) in enumerate(safe_sheets, 1):
        sheet_nodes.append('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' %
                           (escape(name, {'"': '&quot;'}), index, index))
        rel_nodes.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>' % (index, index))
        overrides.append('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % index)
    styles_rel_id = len(safe_sheets) + 1
    rel_nodes.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' % styles_rel_id)

    workbook_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>%s</sheets></workbook>""" % "".join(sheet_nodes)
    workbook_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s</Relationships>""" % "".join(rel_nodes)

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES % "".join(overrides))
        archive.writestr("_rels/.rels", ROOT_RELS)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/styles.xml", STYLES)
        for index, (_, rows, widths) in enumerate(safe_sheets, 1):
            archive.writestr("xl/worksheets/sheet%d.xml" % index, _worksheet(rows, widths))
    return output.getvalue()
