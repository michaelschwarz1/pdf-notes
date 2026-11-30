# syntax=docker/dockerfile:1.7
# Erkennungsdienst ohne Oberfläche (python -m pdf_notes.dienst), z. B. für Capellio.
#   docker build -t pdf-notes-dienst .
#   docker run -p 8000:8000 pdf-notes-dienst
# Nur für interne Netze gedacht: keine Anmeldung, kein TLS.
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
# Das deutsche Modell aus tessdata_best wie in der Windows-App: Das kleine Modell des Pakets liest
# Stimmbezeichnungen spürbar schlechter („Horn inEs“ statt „Horn in Es“).
ADD --checksum=sha256:8407331d6aa0229dc927685c01a7938fc5a641d1a9524f74838cdac599f0d06e     https://github.com/tesseract-ocr/tessdata_best/raw/main/deu.traineddata     /usr/share/tesseract-ocr/5/tessdata/deu.traineddata
RUN chmod 644 /usr/share/tesseract-ocr/5/tessdata/deu.traineddata

WORKDIR /app
# Die Oberfläche (Tkinter) und HEIC-Fotos braucht der Dienst nicht
RUN pip install --no-cache-dir "pymupdf>=1.24.0" "pillow>=10.0.0" "pytesseract>=0.3.10"
COPY LICENSE ./
COPY pdf_notes ./pdf_notes
LABEL org.opencontainers.image.licenses="AGPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/michaelschwarz1/pdf-notes"

RUN useradd --system --uid 10001 dienst
USER dienst

# OMP_THREAD_LIMIT=1: pdf-notes startet mehrere Tesseract-Prozesse parallel; mit OpenMP-Threads je
# Prozess bremsen sie sich gegenseitig aus (gemessen: 6 Minuten statt 9 Sekunden für 67 Seiten).
ENV PYTHONUNBUFFERED=1 PDF_NOTES_PARALLEL=1 OMP_THREAD_LIMIT=1
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/gesundheit')" || exit 1
CMD ["python", "-m", "pdf_notes.dienst", "--port", "8000"]
