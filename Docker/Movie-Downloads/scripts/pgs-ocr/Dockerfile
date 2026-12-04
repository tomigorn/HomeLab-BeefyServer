# OCR for scripts/pgs-subtitles.py: Tesseract with the tessdata_best models (the fast ones read ! as l) plus Debian's fast English as the second pass, run throw-away (no network, nobody, read-only).
# Build: sudo docker build --network host -t pgs-ocr:local Docker/Movie-Downloads/scripts/pgs-ocr
FROM debian:trixie-slim
ARG TESSDATA_BEST=e12c65a915945e4c28e237a9b52bc4a8f39a0cec
ARG LANGS="eng deu fra spa por ita nld dan swe nor fin pol ces slk hun ron bul ell tur ukr rus hrv srp slv est lav lit isl cat glg eus ara heb hin ind msa vie tha kor jpn chi_sim chi_tra"
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr curl ca-certificates \
    && mkdir -p /usr/share/tessdata_best/words && cd /usr/share/tessdata_best \
    && for l in $LANGS; do curl -fsSL -o $l.traineddata https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/$TESSDATA_BEST/$l.traineddata || exit 1; done \
    && for l in $LANGS; do combine_tessdata -u $l.traineddata /tmp/$l. >/dev/null && dawg2wordlist /tmp/$l.lstm-unicharset /tmp/$l.lstm-word-dawg words/$l.words >/dev/null 2>&1 || true; rm -f /tmp/$l.*; done \
    && apt-get purge -y curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*
ENV TESSDATA_PREFIX=/usr/share/tessdata_best
USER 65534:65534
ENV OMP_THREAD_LIMIT=1
ENTRYPOINT ["tesseract"]
