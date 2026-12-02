"""Procedural, supersampled wireframe orbs in the explorer's existing palette."""
from functools import lru_cache
import math
import random
from PIL import Image, ImageDraw, ImageFilter

PALETTE={'project':'#74d7c0','knowledge':'#b497f5','chat':'#75b3e4'}

def tint(color,amount):
    rgb=tuple(int(color[i:i+2],16) for i in (1,3,5))
    return tuple(round(c+(255-c)*amount) for c in rgb)

@lru_cache(maxsize=96)
def render_orb(kind,radius,variant=0,active=False):
    """Return RGBA pixels, never scaling the desktop's text or labels."""
    supersample=2
    radius=max(8,int(radius))
    pad=max(6,round(radius*.25))
    size=(radius+pad)*2
    canvas_size=size*supersample
    center=canvas_size/2
    r=radius*supersample*.88
    hue=PALETTE[kind]
    mesh=Image.new('RGBA',(canvas_size,canvas_size))
    draw=ImageDraw.Draw(mesh)
    phase=variant*.73
    def point(theta,phi):
        wave=1+.12*math.sin(5*phi+phase+2*theta)*math.sin(theta)**2+.055*math.cos(7*theta+phase)
        x=math.sin(theta)*math.cos(phi)*wave
        y=math.cos(theta)*wave
        z=math.sin(theta)*math.sin(phi)*wave
        y,z=y*.92-z*.392,y*.392+z*.92
        x,y=x*.955-y*.296,x*.296+y*.955
        return center+x*r,center+y*r,z
    # Dark interior keeps graph edges behind the orb rather than through its mesh.
    silhouette=[]
    for i in range(160):
        a=i*math.tau/160
        wave=1+.035*math.sin(5*a+phase)+.025*math.cos(7*a-phase)
        silhouette.append((center+math.cos(a)*r*wave,center+math.sin(a)*r*wave))
    draw.polygon(silhouette,fill=(12,16,27,255))
    curves=[]
    for i in range(27):
        phi=math.tau*i/27
        curves.append([point(math.pi*j/64,phi) for j in range(65)])
    for i in range(1,21):
        theta=math.pi*i/21
        curves.append([point(theta,math.tau*j/100) for j in range(101)])
    # Render back-facing segments first, then the brighter foreground mesh.
    wire=Image.new('RGBA',mesh.size)
    wd=ImageDraw.Draw(wire)
    for front in (False,True):
        for points in curves:
            for a,b in zip(points,points[1:]):
                depth=(a[2]+b[2])/2
                if (depth>=0)!=front:continue
                brightness=max(0,min(1,(depth+1)/2))
                alpha=int((45+brightness*185)*(1.15 if active else 1))
                wd.line((a[0],a[1],b[0],b[1]),fill=(*tint(hue,.04+brightness*.12),min(255,alpha)),width=1 if not front else supersample)
    glow=wire.filter(ImageFilter.GaussianBlur(max(2,radius*.045)*supersample))
    result=Image.alpha_composite(mesh,glow)
    result=Image.alpha_composite(result,glow)
    result=Image.alpha_composite(result,wire.filter(ImageFilter.GaussianBlur(2*supersample)))
    result=Image.alpha_composite(result,wire)
    particles=ImageDraw.Draw(result)
    rng=random.Random(variant+31)
    for _ in range(24 if radius>25 else 10):
        a=rng.random()*math.tau
        dist=r*(1.07+rng.random()*.17)
        x=center+math.cos(a)*dist;y=center+math.sin(a)*dist
        dot=supersample*(.55 if radius<35 else .7)
        particles.ellipse((x-dot,y-dot,x+dot,y+dot),fill=(*tint(hue,.2),rng.randrange(80,190)))
    return result.resize((size,size),Image.Resampling.LANCZOS)
