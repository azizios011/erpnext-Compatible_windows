# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Frappe-free unit tests for how the AI & OCR Helper hands documents to Flow.

A PDF is sent as images of its pages (rendered with pypdfium2, longest side at most
2000px, 10 pages at most), an image another user owns is copied, and extraction runs
one Flow session per document. The rendering tests need pypdfium2 and Pillow and skip
without them; the rest run anywhere. Run outside a site, from the app root:

	python3 erpnext/custom_modules/facturation/tests/test_ai_ocr_flow_attachments.py -v
"""

import hashlib
import importlib.util
import inspect
import io
import re
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

_PACKAGE = Path(__file__).resolve().parents[1]
_APP_ROOT = _PACKAGE.parents[1]

try:
	from PIL import Image
except ImportError:  # pragma: no cover
	Image = None


def _load_helper(frappe):
	"""ai_ocr_helper.py over a stub frappe: it binds frappe and its two sibling modules
	at import, so the stubs go into sys.modules first."""
	frappe.utils = types.SimpleNamespace(cint=lambda v: int(v or 0), nowdate=lambda: "2027-01-02")
	base = types.ModuleType("erpnext.custom_modules.facturation.facturation_base")
	base.JOURNAL_BY_DOCTYPE = {"Facture Achat": {}, "Facture Vente": {}}
	formats = types.ModuleType("erpnext.custom_modules.facturation.print_format_api")
	formats.PRINT_FORMAT_DOCTYPES = set()
	with mock.patch.dict(
		sys.modules,
		{
			"frappe": frappe,
			"frappe.utils": frappe.utils,
			"erpnext.custom_modules.facturation.facturation_base": base,
			"erpnext.custom_modules.facturation.print_format_api": formats,
		},
	):
		spec = importlib.util.spec_from_file_location("ai_ocr_helper_under_test", _PACKAGE / "ai_ocr_helper.py")
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
	return module


def _minimal_pdf(sizes: list[tuple[int, int]]) -> bytes:
	"""A valid PDF with one blank page per (width, height) in points, written by hand."""
	pages_id, catalog_id = len(sizes) + 1, len(sizes) + 2
	objects = [
		f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {w} {h}] /Resources << >> >>".encode() for w, h in sizes
	]
	objects.append(
		f"<< /Type /Pages /Kids [{' '.join(f'{i + 1} 0 R' for i in range(len(sizes)))}] /Count {len(sizes)} >>".encode()
	)
	objects.append(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
	out = bytearray(b"%PDF-1.4\n")
	offsets = []
	for number, body in enumerate(objects, start=1):
		offsets.append(len(out))
		out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
	xref = len(out)
	out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
	for offset in offsets:
		out += f"{offset:010d} 00000 n \n".encode()
	out += f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
	return bytes(out)


def _png_size(png: bytes) -> tuple[int, int]:
	with Image.open(io.BytesIO(png)) as image:
		image.load()
		return image.size


class _PermissionError(Exception):
	pass


def _frappe(user: str = "accountant@example.com"):
	"""The slice of frappe the attachment helpers touch."""
	stub = types.ModuleType("frappe")
	stub._ = lambda value, *a, **k: value
	stub.whitelist = lambda *a, **k: lambda function: function
	stub.PermissionError = _PermissionError
	stub.session = types.SimpleNamespace(user=user)
	stub.checks = []  # permission checks, in order
	stub.inserted = []  # File docs the helper created
	stub.existing_files = {}  # (doctype, file_name, owner) -> name, as the lookup of an owned file sees it
	stub.allowed_doctypes = {"Facture Achat", "File"}

	def has_permission(doctype, ptype="read", doc=None, user=None, verbose=False, parent_doctype=None, debug=False, throw=False):
		stub.checks.append((doctype, ptype, getattr(doc, "name", doc)))
		allowed = doctype in stub.allowed_doctypes
		if not allowed and throw:
			raise _PermissionError("No permission")
		return allowed

	stub.has_permission = has_permission
	stub.db = types.SimpleNamespace(
		exists=lambda *a, **k: True,
		get_value=lambda doctype, filters, field: stub.existing_files.get((doctype, filters.get("file_name"), filters.get("owner"))),
		get_single_value=lambda *a: None,
	)

	class _NewFile(types.SimpleNamespace):
		def insert(self):
			self.name = f"new-{len(stub.inserted) + 1}"
			stub.inserted.append(self)
			stub.existing_files[("File", self.file_name, stub.session.user)] = self.name
			return self

	stub.get_doc = lambda arg, name=None: _NewFile(**arg) if isinstance(arg, dict) else _NewFile(name=name)
	return stub


def _file(name="abc12345.pdf", file_name="invoice.pdf", owner="Administrator", content=b""):
	return types.SimpleNamespace(
		name=name,
		file_name=file_name,
		file_url=f"/private/files/{file_name}",
		owner=owner,
		get_content=lambda: content,
	)


def _needs_pdf_rendering(testcase):
	try:
		import pypdfium2  # noqa: F401
	except ImportError:
		testcase.skipTest("pypdfium2 absent")
	if Image is None:
		testcase.skipTest("Pillow absent")


class TestPdfRendering(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		if Image is None:
			raise unittest.SkipTest("Pillow absent")
		cls.helper = _load_helper(_frappe())

	def test_each_page_is_a_png_no_longer_than_2000px(self):
		# A4 portrait, A4 landscape and a wide page: the longest side is what gets capped.
		pages = self.helper.render_pdf_pages_to_png(_minimal_pdf([(595, 842), (842, 595), (1200, 400)]))
		self.assertEqual(len(pages), 3)
		for png in pages:
			self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
		sizes = [_png_size(png) for png in pages]
		self.assertEqual(sizes[0], (1414, 2000))
		self.assertEqual(sizes[1], (2000, 1414))
		self.assertEqual(sizes[2], (2000, 667))
		for width, height in sizes:
			self.assertLessEqual(max(width, height), 2000)
		# aspect ratios survive the scaling
		self.assertAlmostEqual(sizes[0][0] / sizes[0][1], 595 / 842, places=2)
		self.assertAlmostEqual(sizes[2][0] / sizes[2][1], 1200 / 400, places=2)

	def test_a_small_page_is_drawn_to_size_not_upscaled_blurry(self):
		[png] = self.helper.render_pdf_pages_to_png(_minimal_pdf([(300, 500)]))
		self.assertEqual(_png_size(png), (1200, 2000))

	def test_at_most_ten_pages(self):
		pages = self.helper.render_pdf_pages_to_png(_minimal_pdf([(595, 842)] * 12))
		self.assertEqual(len(pages), 10)
		self.assertEqual(self.helper.PDF_PAGE_MAX, 10)

	def test_limits_are_parameters(self):
		pages = self.helper.render_pdf_pages_to_png(_minimal_pdf([(595, 842)] * 3), max_side=500, max_pages=2)
		self.assertEqual([_png_size(png) for png in pages], [(354, 500), (354, 500)])

	def test_defaults_are_the_documented_ones(self):
		self.assertEqual(self.helper.PDF_PAGE_MAX_SIDE, 2000)
		self.assertEqual(inspect.signature(self.helper.render_pdf_pages_to_png).parameters["max_side"].default, 2000)

	def test_pages_differ(self):
		first, second = self.helper.render_pdf_pages_to_png(_minimal_pdf([(595, 842), (842, 595)]))
		self.assertNotEqual(_png_size(first), _png_size(second))

	def test_corrupt_pdf_raises(self):
		with self.assertRaises(Exception):
			self.helper.render_pdf_pages_to_png(b"not a pdf")


class TestPageFileNames(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.helper = _load_helper(_frappe())

	def test_name_is_safe_and_follows_the_pdf(self):
		self.assertEqual(self.helper._page_file_name("Facture Achat 2026.pdf", "abc12345", 3), "Facture_Achat_2026-abc12345_page_03.png")
		self.assertEqual(self.helper._page_file_name("../../etc/passwd", "abc12345", 1), "passwd-abc12345_page_01.png", "only the base name")
		self.assertEqual(self.helper._page_file_name("../../etc/passwd.pdf", "abc12345", 1), "passwd-abc12345_page_01.png")
		self.assertEqual(self.helper._page_file_name("", "abc12345", 12), "document-abc12345_page_12.png")
		self.assertLessEqual(len(self.helper._page_file_name("x" * 300 + ".pdf", "abc12345", 1)), 60 + 1 + 8 + len("_page_01.png"))


class TestFlowAttachmentFiles(unittest.TestCase):
	def setUp(self):
		self.frappe = _frappe()
		self.helper = _load_helper(self.frappe)

	def _pages(self, count=2):
		_needs_pdf_rendering(self)
		return _minimal_pdf([(595, 842)] * count)

	def test_pdf_goes_as_images_of_its_pages(self):
		content = self._pages(2)
		tag = hashlib.sha1(content).hexdigest()[:8]
		file_doc = _file(content=content)
		files, note = self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual(len(files), 2)
		self.assertEqual([f.file_name for f in self.frappe.inserted], [f"invoice-{tag}_page_01.png", f"invoice-{tag}_page_02.png"])
		for created in self.frappe.inserted:
			with self.subTest(file=created.file_name):
				self.assertEqual(created.is_private, 1)
				self.assertEqual(created.attached_to_doctype, "Facture Achat")
				self.assertEqual(created.attached_to_name, "FA-0001")
				self.assertEqual(created.attached_to_field, "attachment")
				self.assertTrue(created.content.startswith(b"\x89PNG"))
		self.assertIn("Pages 1-2 of invoice.pdf are attached as images", note)
		self.assertIn("OCR context", note, "the extracted text is announced as secondary")

	def test_read_permission_on_the_document_is_checked_first(self):
		file_doc = _file(content=self._pages(1))
		self.frappe.allowed_doctypes.discard("Facture Achat")
		with self.assertRaises(_PermissionError):
			self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual(self.frappe.checks, [("Facture Achat", "read", "FA-0001")])
		self.assertEqual(self.frappe.inserted, [], "nothing is created for a caller who may not read the document")

	def test_read_permission_on_the_file_is_checked_too(self):
		file_doc = _file(content=self._pages(1))
		self.frappe.allowed_doctypes.discard("File")
		with self.assertRaises(_PermissionError):
			self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual(self.frappe.checks, [("Facture Achat", "read", "FA-0001"), ("File", "read", "abc12345.pdf")])
		self.assertEqual(self.frappe.inserted, [])

	def test_pdf_for_a_text_only_model_stays_the_file(self):
		file_doc = _file(content=self._pages(1))
		files, note = self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=False)
		self.assertEqual(files, ["abc12345.pdf"])
		self.assertEqual(note, "")
		self.assertEqual(self.frappe.inserted, [])

	def test_rendered_pages_are_reused_on_a_second_run(self):
		file_doc = _file(content=self._pages(2))
		files, _note = self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		again, _note = self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual((files, again), (["new-1", "new-2"], ["new-1", "new-2"]))
		self.assertEqual(len(self.frappe.inserted), 2, "the same PDF renders the same names: no duplicates")

	def test_pages_of_another_pdf_or_of_another_user_are_not_reused(self):
		file_doc = _file(content=self._pages(2))
		self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		# A replaced attachment: another File name alone keeps the pages, other bytes do not.
		same_bytes = _file(name="def67890.pdf", content=file_doc.get_content())
		files, _note = self.helper._flow_attachment_files(same_bytes, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual(files, ["new-1", "new-2"])
		other_pdf = _file(name="def67890.pdf", content=self._pages(1))
		files, _note = self.helper._flow_attachment_files(other_pdf, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual(files, ["new-3"], "another PDF has another tag")
		self.frappe.session.user = "colleague@example.com"
		files, _note = self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual(files, ["new-4", "new-5"], "Flow takes only the caller's own files: another user gets their own copy")
		self.assertEqual(len(self.frappe.inserted), 5)

	def test_image_owned_by_someone_else_is_copied_for_the_session_user(self):
		file_doc = _file(name="img99999.png", file_name="scan.jpg", owner="Administrator", content=b"\xff\xd8jpeg")
		files, note = self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual(files, ["new-1"])
		[created] = self.frappe.inserted
		self.assertEqual((created.file_name, created.is_private, created.content), ("scan.jpg", 1, b"\xff\xd8jpeg"))
		self.assertEqual((created.attached_to_doctype, created.attached_to_name), ("Facture Achat", "FA-0001"))
		self.assertEqual(note, "")

	def test_image_owned_by_the_session_user_is_sent_as_is(self):
		file_doc = _file(name="img99999.png", file_name="scan.jpg", owner="accountant@example.com", content=b"\xff\xd8jpeg")
		files, note = self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual(files, ["img99999.png"])
		self.assertEqual(self.frappe.inserted, [])

	def test_other_files_are_sent_as_they_are(self):
		file_doc = _file(name="tbl00001.xlsx", file_name="lines.xlsx", owner="Administrator", content=b"PK")
		files, note = self.helper._flow_attachment_files(file_doc, "Facture Achat", "FA-0001", "attachment", vision=True)
		self.assertEqual((files, note), (["tbl00001.xlsx"], ""))
		self.assertEqual(self.frappe.checks[:2], [("Facture Achat", "read", "FA-0001"), ("File", "read", "tbl00001.xlsx")])


class TestOneSessionPerDocument(unittest.TestCase):
	def setUp(self):
		self.frappe = _frappe()
		self.helper = _load_helper(self.frappe)
		self.sessions = []

		def new_session(agent, *, model, title, source, approval_mode):
			session = types.SimpleNamespace(name=f"sess-{len(self.sessions) + 1}", agent=agent, model=model, chats=[])

			def chat(message, attachments=None, reference_doctype=None, reference_name=None):
				session.chats.append((message, attachments, reference_doctype, reference_name))
				return types.SimpleNamespace(name=f"run-{len(self.sessions)}", status="Running")

			session.chat = chat
			self.sessions.append({"session": session, "title": title, "source": source, "approval": approval_mode, "model": model})
			return session

		flow_session = types.ModuleType("frappe.flow.lib.session")
		flow_session.new_session = new_session
		self.enterContext(mock.patch.dict(sys.modules, {"frappe.flow.lib.session": flow_session}))
		self.enterContext(mock.patch.object(self.helper, "_canonical_prompt", lambda doctype: "CANONICAL PROMPT"))
		self.enterContext(mock.patch.object(self.helper, "_model_sees_images", lambda model: True))

	def _sections(self, vision):
		def per_doc(doctype, docname, tab_prompt="", tab_schema="", *, vision=True):
			return f"### Document: {doctype} `{docname}`", [f"file-{docname}"]

		return per_doc

	def _run(self, names=("FA-0001", "FA-0002", "FA-0003"), **kwargs):
		patch = self.enterContext(mock.patch.object(self.helper, "_per_doc_prompt_and_attachments", self._sections(True)))
		return self.helper._run_extraction(
			"Facture Achat", list(names), "erpnext/facturation-vlm", "m1", approval="Auto", extra_prompt="", tab_prompt="", tab_schema="", **kwargs
		), patch

	def test_one_session_per_document(self):
		result, _ = self._run()
		self.assertEqual(len(self.sessions), 3)
		for started, name in zip(self.sessions, ("FA-0001", "FA-0002", "FA-0003")):
			session = started["session"]
			with self.subTest(name=name):
				self.assertEqual(len(session.chats), 1, "a session carries one document")
				message, attachments, ref_doctype, ref_name = session.chats[0]
				self.assertIn(f"### Document: Facture Achat `{name}`", message)
				self.assertNotIn("FA-0002" if name != "FA-0002" else "FA-0001", message.split("**Canonical")[1], "no other document in it")
				self.assertEqual(attachments, [f"file-{name}"])
				self.assertEqual((ref_doctype, ref_name), ("Facture Achat", name))
				self.assertEqual(started["approval"], "Auto")
				self.assertEqual(started["source"], "Agent")
				self.assertIn(name, started["title"])

	def test_response_keeps_the_single_session_fields_and_lists_every_run(self):
		result, _ = self._run()
		self.assertTrue(result["ok"])
		self.assertEqual((result["session_name"], result["run_name"]), ("sess-1", "run-1"), "the first run drives the panel")
		self.assertEqual([r["name"] for r in result["runs"]], ["FA-0001", "FA-0002", "FA-0003"])
		self.assertEqual([r["flow_url"] for r in result["runs"]], ["/flow/sess-1", "/flow/sess-2", "/flow/sess-3"])
		self.assertEqual(result["failed"], [])
		self.assertEqual(result["error"], "")

	def test_one_failing_document_does_not_stop_the_others(self):
		def per_doc(doctype, docname, tab_prompt="", tab_schema="", *, vision=True):
			if docname == "FA-0002":
				raise _PermissionError("No permission")
			return f"### Document: {doctype} `{docname}`", []

		self.enterContext(mock.patch.object(self.helper, "_per_doc_prompt_and_attachments", per_doc))
		result = self.helper._run_extraction("Facture Achat", ["FA-0001", "FA-0002", "FA-0003"], "a", "m1", approval="Auto", extra_prompt="", tab_prompt="", tab_schema="")
		self.assertTrue(result["ok"])
		self.assertEqual(len(self.sessions), 2)
		self.assertEqual(result["failed"], [{"doctype": "Facture Achat", "name": "FA-0002", "error": "No permission"}])
		self.assertIn("FA-0002: No permission", result["error"])

	def test_all_failing_is_an_error(self):
		self.enterContext(mock.patch.object(self.helper, "_per_doc_prompt_and_attachments", mock.Mock(side_effect=_PermissionError("No permission"))))
		result = self.helper._run_extraction("Facture Achat", ["FA-0001"], "a", "m1", approval="Auto", extra_prompt="", tab_prompt="", tab_schema="")
		self.assertFalse(result["ok"])
		self.assertEqual(result["error"], "FA-0001: No permission")
		self.assertEqual((result["runs"], result["flow_url"]), ([], "/flow"))

	def test_tab_prompt_only_goes_to_the_first_document_and_the_canonical_prompt_to_a_session_without_one(self):
		per_doc = mock.Mock(side_effect=lambda doctype, docname, tab_prompt="", tab_schema="", *, vision=True: ("section", []))
		self.enterContext(mock.patch.object(self.helper, "_per_doc_prompt_and_attachments", per_doc))
		self.helper._run_extraction("Facture Achat", ["FA-0001", "FA-0002"], "a", "m1", approval="Auto", extra_prompt="extra", tab_prompt="TAB PROMPT", tab_schema="{}")
		self.assertEqual([c.kwargs["tab_prompt"] for c in per_doc.call_args_list], ["TAB PROMPT", ""])
		self.assertNotIn("CANONICAL PROMPT", self.sessions[0]["session"].chats[0][0])
		self.assertIn("CANONICAL PROMPT", self.sessions[1]["session"].chats[0][0])
		for started in self.sessions:
			self.assertIn("Extra user instructions: extra", started["session"].chats[0][0])

	def test_approval_mode_and_vision_follow_the_call(self):
		per_doc = mock.Mock(side_effect=lambda doctype, docname, tab_prompt="", tab_schema="", *, vision=True: ("section", []))
		self.enterContext(mock.patch.object(self.helper, "_per_doc_prompt_and_attachments", per_doc))
		self.helper._run_extraction("Facture Achat", ["FA-0001"], "a", "m1", approval="Auto-approve", extra_prompt="", tab_prompt="", tab_schema="")
		self.assertEqual(self.sessions[0]["approval"], "Auto-approve")
		self.assertTrue(per_doc.call_args.kwargs["vision"], "a model that may see images gets the pages")

	def test_a_text_only_model_keeps_the_pdf_as_a_file(self):
		per_doc = mock.Mock(side_effect=lambda doctype, docname, tab_prompt="", tab_schema="", *, vision=True: ("section", []))
		self.enterContext(mock.patch.object(self.helper, "_per_doc_prompt_and_attachments", per_doc))
		self.enterContext(mock.patch.object(self.helper, "_model_sees_images", lambda model: False))
		self.helper._run_extraction("Facture Achat", ["FA-0001"], "a", "m1", approval="Auto", extra_prompt="", tab_prompt="", tab_schema="")
		self.assertFalse(per_doc.call_args.kwargs["vision"])


class TestAutoApproveDefaultsOff(unittest.TestCase):
	def test_api_default_is_0(self):
		helper = _load_helper(_frappe())
		self.assertEqual(inspect.signature(helper.run_ai_helper).parameters["auto_approve"].default, 0)

	def test_panel_checkbox_starts_unchecked(self):
		panel = _APP_ROOT / "public" / "js" / "facturation_ai_panel.bundle.js"
		if not panel.exists():
			self.skipTest("panel script not found")
		source = panel.read_text(encoding="utf-8")
		self.assertIsNone(re.search(r"autoApprove:\s*mode\s*===\s*[\"']extract[\"']", source), "extract mode no longer pre-checks the box")
		self.assertRegex(source, r"autoApprove:\s*false")


if __name__ == "__main__":
	unittest.main(verbosity=2)
