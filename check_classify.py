"""Classify one image and exit nonzero unless the label is trash, recycling, or unknown.

  python check_classify.py photo.jpg
"""

import json
import sys

from sorter import LABELS, classify_file


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: python check_classify.py photo.jpg")
    result = classify_file(sys.argv[1])
    print(json.dumps(result))
    if result["label"] not in LABELS:
        sys.exit(1)


if __name__ == "__main__":
    main()
