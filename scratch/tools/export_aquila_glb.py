"""Export the committed block structure to a portable glTF 2.0 binary."""
from __future__ import annotations
import json
import math
import struct
from pathlib import Path
from hashlib import sha256
from collections import defaultdict

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'scratch/aquila-1a5c7736-views'
doc=json.loads((BASE/'structure.json').read_text(encoding='utf-8'))
blocks=doc['blocks']; nets=doc['nets']
children=defaultdict(list)
for b in blocks.values(): children[b.get('parent_id')].append(b['id'])
world={}
def place(i,px=0,py=0,z=0):
 b=blocks[i]; world[i]=(px+b['x'], py+b['y'], z)
 for c in children[i]: place(c,px+b['x'],py+b['y'],z+90)
for i in children[None]: place(i)
positions=[]; colors=[]; indices=[]; groups=defaultdict(list)
palette={'io':(.42,.58,.68,1),'register':(.53,.46,.67,1),'counter':(.39,.58,.45,1),'mux':(.62,.52,.35,1),'alu':(.62,.42,.51,1),'logic':(.48,.53,.60,1),'fifo':(.40,.56,.58,1),'memory':(.61,.52,.38,1)}
def cube(x,y,z,w,h,d,color):
 base=len(positions)//3
 verts=[(0,0,0),(1,0,0),(1,1,0),(0,1,0),(0,0,1),(1,0,1),(1,1,1),(0,1,1)]
 for vx,vy,vz in verts:
  positions.extend((x+vx*w,y+vy*h,z+vz*d)); colors.extend(color)
 for face in ((4,5,6,7),(0,3,2,1),(0,1,5,4),(2,3,7,6),(1,2,6,5),(3,0,4,7)):
  a=[base+j for j in face]; indices.extend((a[0],a[1],a[2],a[0],a[2],a[3]))
for i,b in blocks.items():
 x,y,z=world[i]; w=max(35,float(b.get('width') or 120)); h=max(34,float(b.get('depth') or 74))
 cube(x,y,z,w,h,28,palette.get(b['kind'],(.5,.52,.55,1)))
 groups[b['kind']].append(b['name'])
# Straight port-to-port connections, on a raised routing plane for visual inspection.
line_points=[]
for n in nets.values():
 a=n.get('from') or {}; c=n.get('to') or {}
 ai,bi=a.get('block'),c.get('block')
 if ai not in world or bi not in world: continue
 x,y,z=world[ai]; xx,yy,zz=world[bi]
 ba,bb=blocks[ai],blocks[bi]
 x+=max(35,float(ba.get('width') or 120))/2; y+=35
 xx+=max(35,float(bb.get('width') or 120))/2; yy+=35
 mid=(x+xx)/2
 line_points.extend(((x,y,z+40),(mid,y,z+56),(mid,yy,z+56),(xx,yy,zz+40)))
# Binary glTF buffers: box geometry and line strips.
raw=bytearray()
def addbuf(data,alignment=4):
 while len(raw)%alignment: raw.append(0)
 off=len(raw); raw.extend(data); return off,len(data)
def accessor_floats(vals,typ,component=5126,target=34962):
 data=struct.pack('<'+('f'*len(vals)),*vals); off,size=addbuf(data)
 n={'VEC3':3,'VEC4':4}[typ]
 return {'bufferView':view(off,size,target),'componentType':component,'count':len(vals)//n,'type':typ}
views=[]
def view(off,size,target=None):
 v={'buffer':0,'byteOffset':off,'byteLength':size}
 if target:v['target']=target
 views.append(v);return len(views)-1
posacc=accessor_floats(positions,'VEC3'); colacc=accessor_floats(colors,'VEC4')
ioff,isize=addbuf(struct.pack('<'+'I'*len(indices),*indices)); iview=view(ioff,isize,34963)
primitives=[{'attributes':{'POSITION':posacc,'COLOR_0':colacc},'indices':{'bufferView':iview,'componentType':5125,'count':len(indices),'type':'SCALAR'},'mode':4,'material':0}]
if line_points:
 lacc=accessor_floats([v for pt in line_points for v in pt],'VEC3',target=34962)
 primitives.append({'attributes':{'POSITION':lacc},'mode':3,'material':1})
jsondoc={'asset':{'version':'2.0','generator':'ChipDesign Aquila structure export'},'scene':0,'scenes':[{'nodes':[0]}],
 'nodes':[{'name':'Aquila hierarchy','mesh':0,'extras':{'source':'rtl-structure@1','design_id':doc['design_id'],'blocks':len(blocks),'nets':len(nets)}}],
 'meshes':[{'name':'Aquila hierarchical RTL block diagram','primitives':primitives}],
 'materials':[{'name':'EDA module palette','pbrMetallicRoughness':{'baseColorFactor':[1,1,1,1],'metallicFactor':0.12,'roughnessFactor':0.72},'doubleSided':True},
 {'name':'Interconnect','pbrMetallicRoughness':{'baseColorFactor':[0.38,0.48,0.59,0.78],'metallicFactor':0.1,'roughnessFactor':0.5},'alphaMode':'BLEND','doubleSided':True}],
 'bufferViews':views,'accessors':[posacc,colacc]+([lacc] if line_points else []),
 'buffers':[{'byteLength':len(raw)}]}
j=json.dumps(jsondoc,separators=(',',':')).encode(); j+=b' '*((-len(j))%4); raw.extend(b'\0'*((-len(raw))%4))
total=12+8+len(j)+8+len(raw); glb=struct.pack('<III',0x46546c67,2,total)+struct.pack('<II',len(j),0x4e4f534a)+j+struct.pack('<II',len(raw),0x004e4942)+raw
path=BASE/'aquila_soc.glb'; path.write_bytes(glb)
meta={'design_id':doc['design_id'],'revision_id':'e4074c5a19064486b820ea9a93e5a9ea','format':'glTF 2.0 binary',
 'file':path.name,'size_bytes':len(glb),'sha256':'sha256:'+sha256(glb).hexdigest(),'blocks':len(blocks),'nets':len(nets),
 'wire_segments':sum(max(0,len(line_points)//3//4) for _ in [0]),'scope_count':len(set(b.get('parent_id') for b in blocks.values()))}
(BASE/'aquila_soc.glb.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
print(json.dumps(meta))
