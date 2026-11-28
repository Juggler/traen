"""The product wiki's tooling: the page format (`schema`), the check and the viewer build.

    python -m scripts.productmap check            # errors exit 1; warnings alone exit 0
    python -m scripts.productmap build [--out P]  # wiki/product/_build/map.html, refused on an error

The wiki itself is `wiki/product/`; `wiki/product/GUIDE.md` says how to write a page. The gate runs
the same check as `product-map` (`scripts/harness/product_map.py`).
"""
