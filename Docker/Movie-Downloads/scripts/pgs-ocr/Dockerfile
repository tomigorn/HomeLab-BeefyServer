# OCR for scripts/pgs-subtitles.py: Tesseract only, run throw-away (no network, nobody, read-only).
# Build: sudo docker build --network host -t pgs-ocr:local Docker/Movie-Downloads/scripts/pgs-ocr
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
      tesseract-ocr-eng tesseract-ocr-deu tesseract-ocr-fra tesseract-ocr-spa tesseract-ocr-por tesseract-ocr-ita tesseract-ocr-nld \
      tesseract-ocr-dan tesseract-ocr-swe tesseract-ocr-nor tesseract-ocr-fin tesseract-ocr-pol tesseract-ocr-ces tesseract-ocr-slk \
      tesseract-ocr-hun tesseract-ocr-ron tesseract-ocr-bul tesseract-ocr-ell tesseract-ocr-tur tesseract-ocr-ukr tesseract-ocr-rus \
      tesseract-ocr-hrv tesseract-ocr-srp tesseract-ocr-slv tesseract-ocr-est tesseract-ocr-lav tesseract-ocr-lit tesseract-ocr-isl \
      tesseract-ocr-cat tesseract-ocr-glg tesseract-ocr-eus tesseract-ocr-ara tesseract-ocr-heb tesseract-ocr-hin tesseract-ocr-ind \
      tesseract-ocr-msa tesseract-ocr-vie tesseract-ocr-tha tesseract-ocr-kor tesseract-ocr-jpn tesseract-ocr-chi-sim tesseract-ocr-chi-tra \
    && rm -rf /var/lib/apt/lists/*
USER 65534:65534
ENV OMP_THREAD_LIMIT=1
ENTRYPOINT ["tesseract"]
