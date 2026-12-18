"""Rebuild the design preview. Requires Windows, Tkinter and Pillow."""
import argparse
import base64
import json
from pathlib import Path
from PIL import Image, ImageFont, ImageDraw
from shapes import paint
HERE = Path(__file__).resolve().parent

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=HERE / "_build")
    parser.add_argument("--font", type=Path, default=Path("C:/Windows/Fonts/msyh.ttc"))
    parser.add_argument("--bold-font", type=Path, default=Path("C:/Windows/Fonts/msyhbd.ttc"))
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    Z = json.loads((HERE / "zodiac.json").read_text(encoding="utf8"))
    def large(s, m="idle"):
        return paint(s, m).resize((240, 198), Image.Resampling.NEAREST)
    im=Image.new('RGB',(1568,800),'#f4f8fb');d=ImageDraw.Draw(im)
    def text(x,y,t,size,col='#0a2a49',bold=False,mid=False):
     font=ImageFont.truetype(str(args.bold_font if bold else args.font),size)
     d.text((x,y),t,font=font,fill=col,anchor='mm' if mid else 'lm')
    d.rectangle([0,0,1568,82],fill='#0A2A49')
    text(38,40,'小满的十二生肖',42,'white',True)
    text(950,42,'马年相识示例    /    每到周年，解锁一种形态',28,'#e2f0fb')
    for i in range(12):
     z=(i+7)%12
     cx=144+256*(i%6); y=100+344*(i//6)
     d.rounded_rectangle((cx-121,y,cx+121,y+333),15,fill='white',outline='#cbdde8',width=3)
     text(cx,y+39,str(i+1)+' 周年',29,'#446887',mid=True)
     a=large(z+5);im.paste(a,(cx-120,y+50),a)
     text(cx,y+286,Z[z][0]+' · '+Z[z][1],35,bold=True,mid=True)
    im.save(output / 'zodiac.png')
    modes=['idle','look','sip','rest','garden','nap','yawn','code','study','bell','bubbles']
    atlas=Image.new('RGBA',(80*16*3,66*len(modes)*10))
    for s in range(29):
     for n,m in enumerate(modes):
      for f in range(16):atlas.paste(paint(s,m,f/8),(80*(16*(s//10)+f),66*((s%10)*len(modes)+n)))
    atlas.save(output / 'sprites.png',compress_level=4)
    template = (HERE / "preview.template.html").read_text(encoding="utf8")
    preview = template.replace("MODES_JSON", json.dumps(modes)).replace(
        "BASE64PNG", base64.b64encode((output / "sprites.png").read_bytes()).decode())
    (output / "preview.html").write_text(preview, encoding="utf8")
    print(output / "preview.html")

if __name__ == "__main__":
    main()
