"""Small filename-based episode navigation, without invented metadata."""
import re

PATTERN=re.compile(r'^(.*?)\s*[. _-]*S(\d{1,3})[. _-]*E(\d{1,4})(?:\b|[. _-])',re.I)
def identity(title):
    match=PATTERN.search(title)
    if not match:return None
    name=match[1].strip(' ._-')
    if not name:return None
    return name,int(match[2]),int(match[3])

def page(store,user,mid,offset=0):
    media=store.media(user,mid)
    if media['kind']!='episode':raise ValueError('不是电视剧单集')
    parsed=identity(media['title'])
    if not parsed:return {'title':media['title'],'recognized':False,'items':[dict(media,season=None,episode=None)],'next':None}
    name,season,episode=parsed
    rows=store.catalog(user,q=name,kind='episode',library=media['library'],limit=100,offset=offset,sort='title')
    episodes=[]
    for row in rows:
        info=identity(row['title'])
        if info and info[0].casefold()==name.casefold():episodes.append(dict(row,season=info[1],episode=info[2]))
    episodes.sort(key=lambda row:(row['season'],row['episode'],row['id']))
    return {'title':name,'recognized':True,'items':episodes,'next':offset+100 if len(rows)==100 else None}
