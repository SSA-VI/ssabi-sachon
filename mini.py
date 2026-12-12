"""Independent desktop window; no browser picture-in-picture restrictions."""
import tkinter as tk, json, sys, urllib.request
from pathlib import Path
from storage import DATA
origin,token=sys.argv[1:3]
root=tk.Tk();root.title('싸비삼촌');root.configure(bg='#101827');root.minsize(190,135);root.geometry('300x210');root.attributes('-topmost',True)
geom=DATA/'mini_geometry.json'
try:root.geometry(json.loads(geom.read_text())['geometry'])
except Exception:pass
num=tk.Label(root,text='–',font=('Malgun Gothic',34,'bold'),bg='#101827',fg='#6ee7b7');num.pack()
answer=tk.Label(root,text='',font=('Malgun Gothic',15,'bold'),bg='#101827',fg='white',wraplength=260);answer.pack(fill='x',expand=True)
source=tk.Label(root,text='대기',font=('Malgun Gothic',10),bg='#101827',fg='#b6c5d5',wraplength=260);source.pack(fill='x')
row=tk.Frame(root,bg='#101827');row.pack(fill='x',pady=5,padx=5)
state={};pin=tk.BooleanVar(value=True)
tk.Checkbutton(row,text='항상 위',variable=pin,command=lambda:root.attributes('-topmost',pin.get()),bg='#101827',fg='white',selectcolor='#253246').pack(side='right')
def close():
    DATA.mkdir(parents=True,exist_ok=True);geom.write_text(json.dumps({'geometry':root.geometry()}));root.destroy()
root.protocol('WM_DELETE_WINDOW',close)
root.bind('<Configure>',lambda e: answer.configure(wraplength=max(150,root.winfo_width()-20)))
def poll():
    global state
    try:
        req=urllib.request.Request(origin+'/mini-state',headers={'X-Local-Token':token});state=json.load(urllib.request.urlopen(req,timeout=.5));num.configure(text=state.get('n','–'),fg='#fbbf24' if state.get('unverified') else '#6ee7b7');answer.configure(text=state.get('t',''));source.configure(text=state.get('f','') or state.get('s',''))
    except Exception:source.configure(text='서버 연결 끊김');num.configure(text='–');answer.configure(text='')
    root.after(350,poll)
poll();root.mainloop()
