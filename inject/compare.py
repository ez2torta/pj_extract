"""Compare two pj_extract output trees (original vs. patched disc).

compare.py original_output patched_output destination
Writes side-by-side contact sheets and cambios.json.
"""
import json
import os
import sys
from PIL import Image, ImageDraw, ImageChops
J, E, O = sys.argv[1:4]
os.makedirs(O, exist_ok=True)
def pngs(top): return {os.path.relpath(os.path.join(r,f),top) for r,_,fs in os.walk(top) for f in fs if f.endswith('.png')}
summary={}
for mode in sorted(os.listdir(E)):
    if not os.path.isdir(os.path.join(E,mode)): continue
    a=pngs(os.path.join(J,mode)); b=pngs(os.path.join(E,mode))
    changed=[]
    for n in sorted(a&b):
        x=Image.open(f'{J}/{mode}/{n}').convert('RGBA'); y=Image.open(f'{E}/{mode}/{n}').convert('RGBA')
        if x.size!=y.size or x.tobytes()!=y.tobytes(): changed.append(n)
    summary[mode]={'igual':len(a&b)-len(changed),'cambiada':changed,'solo_jp':sorted(a-b),'solo_es':sorted(b-a)}
    print(mode,'iguales',len(a&b)-len(changed),'cambiadas',len(changed),'solo_jp',len(a-b),'solo_es',len(b-a))
    cell,cols,rows=256,3,6
    for p in range(0,len(changed),cols*rows):
        sheet=Image.new('RGB',(cols*(2*cell+24),rows*(cell+18)),(40,40,48)); d=ImageDraw.Draw(sheet)
        for i,n in enumerate(changed[p:p+cols*rows]):
            ox,oy=(i%cols)*(2*cell+24),(i//cols)*(cell+18)
            d.text((ox+2,oy+2),n[-60:]+'   JP | ES',fill=(255,255,0))
            for k,top in enumerate((J,E)):
                im=Image.open(f'{top}/{mode}/{n}').convert('RGBA'); im.thumbnail((cell,cell))
                bg=Image.new('RGBA',im.size,(110,110,120,255)); bg.alpha_composite(im)
                sheet.paste(bg.convert('RGB'),(ox+k*(cell+4),oy+16))
        sheet.save(f'{O}/{mode}_{p//(cols*rows)+1:02d}.jpg',quality=85)
json.dump(summary,open(O+'/cambios.json','w'),indent=1)
