"""Draw the icon of the integration: a meter with a drop, half warm, half cold.

uv run --no-project --with pillow scripts/make_icon.py custom_components/minol/brand
"""

import math, sys
from PIL import Image, ImageDraw
S=2048
def drop(cx,cy,r,h):
    # circle plus the two tangents that meet in the tip
    a=math.acos(r/h)
    pts=[(cx,cy-h)]
    start=-math.pi/2+a; end=-math.pi/2-a+2*math.pi
    pts+=[(cx+r*math.cos(start+(end-start)*i/200),cy+r*math.sin(start+(end-start)*i/200)) for i in range(201)]
    return pts
im=Image.new("RGBA",(S,S),(0,0,0,0)); d=ImageDraw.Draw(im)
d.rounded_rectangle((0,0,S-1,S-1),radius=440,fill="#1D3F5E")
c=S/2
d.ellipse((c-800,c-800,c+800,c+800),fill="#FFFFFF")
for k in range(11):
    t=math.radians(150+k*24)
    r1,r2=(590,710)
    w=52
    x1,y1,x2,y2=c+r1*math.cos(t),c+r1*math.sin(t),c+r2*math.cos(t),c+r2*math.sin(t)
    d.line((x1,y1,x2,y2),fill="#1D3F5E",width=w)
    for x,y in((x1,y1),(x2,y2)): d.ellipse((x-w/2,y-w/2,x+w/2,y+w/2),fill="#1D3F5E")
pts=drop(c,c+140,330,640)
m=Image.new("L",(S,S),0); ImageDraw.Draw(m).polygon(pts,fill=255)
col=Image.new("RGBA",(S,S),"#F0722B"); ImageDraw.Draw(col).rectangle((c,0,S,S),fill="#1C9AD6")
im.paste(col,(0,0),m)
for n,s in(("icon.png",256),("icon@2x.png",512)):
    im.resize((s,s),Image.LANCZOS).save(sys.argv[1]+"/"+n,optimize=True)
