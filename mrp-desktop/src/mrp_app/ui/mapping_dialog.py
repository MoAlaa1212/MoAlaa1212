"""Column-matching dialog shown before an import.

Shows the file's first rows and, for each field the app needs, a drop-down of the
file's columns pre-filled with the best guess. For stock movements it also lists the
file's movement codes so each can be mapped to a movement type.
"""

from __future__ import annotations

from mrp_app.i18n import translate_tree

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from mrp_app.domain.schema import TABLES, MovementType
from mrp_app.importing.importer import FilePreview
from mrp_app.importing.mapping import TableMapping
from mrp_app.ui.table_model import DataFrameModel, header_label
from mrp_app.ui.widgets import section_title

NOT_IN_FILE = "— not in file —"
TYPE_LABELS = {
    "ignore": "ignore these rows",
    MovementType.ISSUE.value: "issue (consumption / sale)",
    MovementType.RECEIPT.value: "receipt (purchase / production)",
    MovementType.TRANSFER_OUT.value: "transfer out",
    MovementType.TRANSFER_IN.value: "transfer in",
    "transfer": "transfer (in or out from the quantity)",
    MovementType.ADJUSTMENT.value: "adjustment",
    MovementType.RETURN.value: "customer return",
}
FIELD_HELP = {
    "warehouse": "If the file only has a location like WH/Stock/Shelf 1, pick it: the part before the first / is used.",
}


class MappingDialog(QDialog):
    def __init__(self, path: Path, table: str, preview: FilePreview, current: TableMapping | None, parent=None):
        super().__init__(parent)
        self.table = table
        self.preview = preview
        self.setWindowTitle("Match columns")
        self.resize(980, 720)
        lay = QVBoxLayout(self)

        title = QLabel(f"<b>{path.name}</b> → {table.replace('_', ' ')}")
        lay.addWidget(title)
        if preview.missing_required:
            warn = QLabel(
                "Some required columns could not be found automatically. Pick them below. "
                "Fields marked * are required."
            )
        else:
            warn = QLabel("Columns were matched automatically. Check them and click Import. Fields marked * are required.")
        if preview.notes:
            warn.setText(warn.text() + "<br>" + "<br>".join(preview.notes))
        warn.setWordWrap(True)
        warn.setObjectName("PageSubtitle")
        lay.addWidget(warn)

        lay.addWidget(section_title("First rows of the file"))
        sample = QTableView()
        model = DataFrameModel()
        model.set_frame(preview.sample)
        sample.setModel(model)
        sample.verticalHeader().setVisible(False)
        sample.setMaximumHeight(190)
        sample.resizeColumnsToContents()
        lay.addWidget(sample)

        body = QHBoxLayout()
        left = QWidget()
        form = QFormLayout(left)
        spec = TABLES[table]
        self.boxes: dict[str, QComboBox] = {}
        for canon in spec.columns:
            box = QComboBox()
            box.setProperty("no_tr", True)
            box.addItem(NOT_IN_FILE, "")
            for h in preview.headers:
                box.addItem(h, h)
            chosen = preview.guessed.get(canon)
            idx = box.findData(chosen) if chosen else 0
            box.setCurrentIndex(max(idx, 0))
            label = header_label(canon) + (" *" if canon in spec.required else "")
            if canon in FIELD_HELP:
                box.setToolTip(FIELD_HELP[canon])
            form.addRow(label, box)
            self.boxes[canon] = box
        self.signed = QCheckBox("Quantity has a sign: negative = out, positive = in")
        if table == "movements":
            self.signed.setChecked(bool(current and current.signed_quantities))
            form.addRow("", self.signed)
        body.addWidget(left, 1)

        self.type_boxes: dict[str, QComboBox] = {}
        if table == "movements" and preview.movement_codes:
            right = QWidget()
            rl = QVBoxLayout(right)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.addWidget(section_title("Movement codes in this file"))
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            inner = QWidget()
            grid = QGridLayout(inner)
            for i, (code, guess) in enumerate(preview.movement_codes.items()):
                grid.addWidget(QLabel(code), i, 0)
                box = QComboBox()
                for value, text in TYPE_LABELS.items():
                    box.addItem(text, value)
                box.setCurrentIndex(max(box.findData(guess or "ignore"), 0))
                grid.addWidget(box, i, 1)
                self.type_boxes[code] = box
            scroll.setWidget(inner)
            rl.addWidget(scroll)
            body.addWidget(right, 1)
        lay.addLayout(body, 1)

        self.remember = QCheckBox("Remember these choices for next time")
        self.remember.setChecked(True)
        lay.addWidget(self.remember)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Import")
        buttons.button(QDialogButtonBox.Ok).setObjectName("Primary")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.error = QLabel()
        self.error.setStyleSheet("color: #EB5757;")
        lay.addWidget(self.error)
        translate_tree(self)

    def _accept(self) -> None:
        spec = TABLES[self.table]
        chosen = {c: b.currentData() for c, b in self.boxes.items() if b.currentData()}
        needed = [
            c for c in spec.required
            if c not in chosen
            and not (c == "movement_type" and (self.signed.isChecked() or {"qty_in", "qty_out"} & set(chosen)))
            and not (c == "quantity" and {"qty_in", "qty_out"} & set(chosen))
            and not (c == "warehouse" and "location" in chosen)
            and not (c in ("warehouse", "movement_type") and any("location columns" in n for n in self.preview.notes))
        ]
        if needed:
            self.error.setText("Pick a column for: " + ", ".join(header_label(c) for c in needed))
            return
        self.accept()

    def mapping(self) -> TableMapping:
        columns = {c: b.currentData() for c, b in self.boxes.items() if b.currentData()}
        types = {code: b.currentData() for code, b in self.type_boxes.items() if b.currentData()}
        return TableMapping(columns=columns, movement_types=types, signed_quantities=self.signed.isChecked())
