import json
import sys

from lingua import LanguageDetectorBuilder

detector = LanguageDetectorBuilder.from_all_languages().build()
texts = json.load(sys.stdin)
out = {}
for key, text in texts.items():
    values = detector.compute_language_confidence_values(text)
    out[key] = [[v.language.iso_code_639_3.name.lower(), round(v.value, 4)] for v in values[:3]]
json.dump(out, sys.stdout)
