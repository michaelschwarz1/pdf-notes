import fitz
from pdf_notes.ocr import ocr_page

pdf = 'Abendrot Polka.pdf'
doc = fitz.open(pdf)
for i in [1, 2]:
    page = doc[i - 1]
    text = page.get_text('text') or ''
    print('PAGE', i)
    print('TEXT_LEN', len(text))
    print('TEXT_SNIPPET', repr(text[:500]))
    if not text.strip():
        ocr = ocr_page(page)
        print('OCR_LEN', len(ocr))
        print('OCR_SNIPPET', repr(ocr[:500]))
