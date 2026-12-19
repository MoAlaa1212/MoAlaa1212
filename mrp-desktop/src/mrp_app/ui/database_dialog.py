"""File > Database connection: keep data in the local file or on a shared SQL Server."""

from __future__ import annotations

from mrp_app.i18n import translate_tree

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from mrp_app.storage.connection import DatabaseConfig, open_store
from mrp_app.storage.db import Store


class DatabaseDialog(QDialog):
    """Returns (on accept) `self.config`, `self.password` and `self.copy_local`."""

    def __init__(self, config: DatabaseConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Database connection")
        self.setMinimumWidth(520)
        self.config = DatabaseConfig(**vars(config))
        self.password = ""
        self.copy_local = False
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Keep your data in a file on this PC, or on a SQL Server so several people work on the same "
            "imports and results. The app creates its tables in the database you name; it needs a login "
            "that may create tables there (db_owner, or db_ddladmin + read/write)."
        )
        intro.setWordWrap(True)
        intro.setObjectName("PageSubtitle")
        lay.addWidget(intro)
        self.local = QRadioButton("This PC (local file, backed up before each import)")
        self.server = QRadioButton("Shared SQL Server")
        lay.addWidget(self.local)
        lay.addWidget(self.server)

        self.fields = QWidget()
        form = QFormLayout(self.fields)
        self.host = QLineEdit(config.server)
        self.host.setPlaceholderText(r"SERVER\SQLEXPRESS  or  10.0.0.5,1433")
        self.db = QLineEdit(config.database or "MRP")
        self.user = QLineEdit(config.user)
        self.user.setPlaceholderText("empty = Windows sign-in")
        self.pw = QLineEdit(config.saved_password())
        self.pw.setEchoMode(QLineEdit.Password)
        self.remember = QCheckBox("Remember password on this PC (encrypted for your Windows user)")
        self.remember.setChecked(bool(config.password_dpapi))
        self.encrypt = QCheckBox("Encrypt the connection")
        self.encrypt.setChecked(config.encrypt)
        self.copy = QCheckBox("Copy my local data to the server (only when the server workspace is empty)")
        form.addRow("Server", self.host)
        form.addRow("Database", self.db)
        form.addRow("SQL login", self.user)
        form.addRow("Password", self.pw)
        form.addRow("", self.remember)
        form.addRow("", self.encrypt)
        form.addRow("", self.copy)
        lay.addWidget(self.fields)

        row = QHBoxLayout()
        self.test_btn = QPushButton("Test connection")
        self.test_btn.clicked.connect(self.test)
        self.result = QLabel()
        self.result.setWordWrap(True)
        row.addWidget(self.test_btn)
        row.addWidget(self.result, 1)
        lay.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        translate_tree(self)
        self.local.toggled.connect(self._mode)
        (self.server if config.kind == "sqlserver" else self.local).setChecked(True)
        self._mode()

    def _mode(self) -> None:
        on = self.server.isChecked()
        self.fields.setEnabled(on)
        self.test_btn.setEnabled(on)

    def _collect(self) -> DatabaseConfig:
        c = self.config
        c.kind = "sqlserver" if self.server.isChecked() else "local"
        c.server, c.database, c.user = self.host.text().strip(), self.db.text().strip(), self.user.text().strip()
        c.encrypt = self.encrypt.isChecked()
        return c

    def test(self) -> bool:
        c = self._collect()
        if not c.server or not c.database:
            self.result.setText("Enter the server and database.")
            return False
        try:
            store = open_store(c, None, self.pw.text())  # type: ignore[arg-type]
            n = len(store.batches())
            store.close()
        except Exception as exc:  # noqa: BLE001 - show the driver's message
            self.result.setText(f"Could not connect: {str(exc).splitlines()[0][:300]}")
            return False
        self.result.setText(f"Connected. {n} import(s) already on the server.")
        return True

    def _accept(self) -> None:
        c = self._collect()
        if c.kind == "sqlserver":
            if not self.test():
                return
            self.password = self.pw.text()
            if self.remember.isChecked() and self.password:
                c.remember_password(self.password)
            else:
                c.password_dpapi = ""
            self.copy_local = self.copy.isChecked()
        self.accept()


def server_is_empty(store: Store) -> bool:
    return store.batches().empty
