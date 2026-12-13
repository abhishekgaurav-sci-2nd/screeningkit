"""Resume reader: PDF, DOCX and text, detected from content, with name, email, phone and skills guessed."""
import io
import unittest
import zipfile
from unittest import mock

from app import resume
from app.resume import extract_text, parse_resume

BANK = ["python", "javascript", "sql", "spring", "devops", "general", "hibernate"]

RESUME = """RAHUL VERMA
Senior Software Engineer
rahul.verma@example.com | +91 98765 43210
Skills: Python, SQL, Java Spring Boot, Kubernetes
"""


def make_docx(paragraphs, extra=""):
    body = "".join("<w:p><w:r><w:t>%s</w:t></w:r></w:p>" % p for p in paragraphs) + extra
    doc = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           "<w:body>%s</w:body></w:document>" % body)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("word/document.xml", doc)
    return buf.getvalue()


def make_pdf(lines):
    stream = "BT /F1 12 Tf 14 TL 50 740 Td " + " T* ".join("(%s) Tj" % l for l in lines) + " ET"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream.encode() + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


class ExtractTests(unittest.TestCase):
    def test_plain_text(self):
        self.assertIn("RAHUL VERMA", extract_text(RESUME.encode()))

    def test_latin1_text(self):
        self.assertIn("José", extract_text("José Álvarez\nPython".encode("latin-1")))

    def test_docx(self):
        text = extract_text(make_docx(["Asha Rao", "asha@example.com &amp; more"], "<w:p><w:r><w:t>A</w:t><w:tab/><w:t>B</w:t><w:br/><w:t>C</w:t></w:r></w:p>"))
        self.assertEqual(text.split("\n")[:2], ["Asha Rao", "asha@example.com & more"])
        self.assertIn("A B\nC", text)

    def test_pdf(self):
        text = extract_text(make_pdf(["Rahul Verma", "rahul@example.com", "Python and SQL"]))
        self.assertIn("Rahul Verma", text)
        self.assertIn("Python and SQL", text)

    def test_type_comes_from_content(self):
        # A PDF is a PDF whatever it is called; text that starts like nothing special is text.
        self.assertIn("Hello", extract_text(make_pdf(["Hello"])))
        self.assertIn("Hello", extract_text(b"Hello there"))

    def test_encrypted_pdf_refused(self):
        from pypdf import PdfReader, PdfWriter
        writer = PdfWriter()
        writer.append_pages_from_reader(PdfReader(io.BytesIO(make_pdf(["Secret"]))))
        writer.encrypt("pw")
        buf = io.BytesIO()
        writer.write(buf)
        with self.assertRaisesRegex(ValueError, "password protected"):
            extract_text(buf.getvalue())

    def test_binary_refused(self):
        with self.assertRaisesRegex(ValueError, "Upload a PDF"):
            extract_text(bytes(range(256)) * 20)

    def test_zip_without_document_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("a.txt", "hi")
        with self.assertRaisesRegex(ValueError, "Upload a PDF"):
            extract_text(buf.getvalue())

    def test_empty_and_oversize_refused(self):
        with self.assertRaises(ValueError):
            extract_text(b"")
        with self.assertRaisesRegex(ValueError, "too large"):
            extract_text(b"a" * (resume.MAX_BYTES + 1))

    def test_zip_bomb_docx_refused(self):
        data = make_docx(["x" * 5000])
        with mock.patch.object(resume, "MAX_DOCX_XML_BYTES", 1000):
            with self.assertRaisesRegex(ValueError, "too large"):
                extract_text(data)

    def test_no_text_refused(self):
        with self.assertRaisesRegex(ValueError, "No text found"):
            extract_text(b"   \n  \n")
        with self.assertRaisesRegex(ValueError, "No text found"):
            extract_text(make_pdf([""]))

    def test_cut_to_max_chars(self):
        with mock.patch.object(resume, "MAX_CHARS", 50):
            self.assertEqual(len(extract_text(b"word " * 100)), 50)


class ParseTests(unittest.TestCase):
    def test_typical_resume(self):
        out = parse_resume(RESUME, BANK)
        self.assertEqual(set(out), {"name", "email", "phone", "skills", "other_technologies", "warnings"})
        self.assertEqual(out["name"], "Rahul Verma")
        self.assertEqual(out["email"], "rahul.verma@example.com")
        self.assertEqual(out["phone"], "+91 98765 43210")
        self.assertEqual(out["skills"], ["devops", "python", "spring", "sql"])
        self.assertEqual(out["warnings"], [])

    def test_email_on_first_line(self):
        out = parse_resume("jane.doe@example.com\nJane Doe\n555-123-4567\n", BANK)
        self.assertEqual(out["name"], "Jane Doe")
        self.assertEqual(out["phone"], "555-123-4567")

    def test_no_email(self):
        out = parse_resume("Rahul Verma\nPython developer\n", BANK)
        self.assertEqual(out["email"], "")
        self.assertTrue(any("email" in w.lower() for w in out["warnings"]))

    def test_two_emails(self):
        out = parse_resume("Rahul Verma\nA@Example.com\nb@example.com\n", BANK)
        self.assertEqual(out["email"], "a@example.com")
        self.assertTrue(any("more than one" in w.lower() for w in out["warnings"]))

    def test_name_fallback_from_email(self):
        out = parse_resume("Resume\nProfile Summary\nmeera_nair92@example.com\n", BANK)
        self.assertEqual(out["name"], "Meera Nair")
        self.assertEqual(parse_resume("admin@example.com", BANK)["name"], "")

    def test_aliases(self):
        out = parse_resume("Experience with Spring Boot, Postgres and K8s.", BANK)
        self.assertEqual(out["skills"], ["devops", "spring", "sql"])
        out = parse_resume("Spring Boot and Postgres", ["python"])
        self.assertEqual(out["skills"], [])
        self.assertEqual(parse_resume("Foo", BANK, {"foo": "python"})["skills"], ["python"])

    def test_whole_words_only(self):
        self.assertEqual(parse_resume("I like Javascripts a lot", BANK)["skills"], [])
        self.assertEqual(parse_resume("Javascript, 5 years", BANK)["skills"], ["javascript"])

    def test_general_ignored_and_other_technologies(self):
        out = parse_resume("general knowledge; Kafka, AWS, Redis, Python", BANK)
        self.assertEqual(out["skills"], ["python"])
        self.assertEqual(out["other_technologies"], ["aws", "kafka", "redis"])


if __name__ == "__main__":
    unittest.main()
