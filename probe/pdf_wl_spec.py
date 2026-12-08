import pymupdf
p = r"G:\Documentation\FluentControl 3.7 Manual.pdf"
doc = pymupdf.open(p)
for pg in [386, 387, 388]:
    print("\n" + "#"*72)
    print("PAGE %d" % pg)
    print("#"*72)
    print(doc.load_page(pg-1).get_text())
