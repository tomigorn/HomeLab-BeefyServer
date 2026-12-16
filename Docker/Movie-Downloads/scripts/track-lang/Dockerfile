# Offline language detection for scripts/track-cleanup.py: lingua (all 75 languages, models inside the wheel), run throw-away (no network, nobody, read-only); reads {key: text} JSON on stdin, writes {key: [[code, confidence], ...]}.
# Build: sudo docker build --network host -t track-lang:local Docker/Movie-Downloads/scripts/track-lang
FROM python:3.14.10-alpine3.24
RUN pip install --no-cache-dir lingua-language-detector==2.2.0
COPY detect.py /detect.py
USER 65534:65534
ENTRYPOINT ["python3", "/detect.py"]
