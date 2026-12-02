"""Rendering smoke check for the native desktop; outputs diagnostics locally."""
import json
import sys
import tkinter as tk
from unittest.mock import patch
from kvasir_desktop import App,enable_dpi_awareness,overlaps,ROOT
from run_explorer import connect,graph,detail

def main():
    awareness=enable_dpi_awareness()
    root=tk.Tk()
    app=App(root)
    # This graph rendering check must map Connections before measuring its canvas.
    app.search_tabs.select(app.graph_tab)
    root.update()
    root.update_idletasks()
    with connect(ROOT/'data/memory.sqlite') as db:
        app.data=graph(db)
        node=next(n for n in app.data['nodes'] if n['type']=='knowledge')
        record=detail(db,node['id'])
    app.filter()
    root.update_idletasks()
    app.draw()
    assert len(app.nodes)>0
    assert app.canvas.find_all()
    overview_ids={n['id'] for n in app.nodes}
    group=next(n for n in app.nodes if n.get('members'))
    app.choose(group)
    assert len(app.group_path)==1
    assert all(set(n.get('members',[n['id']]))<=set(group['members']) for n in app.nodes)
    while any(n.get('members') for n in app.nodes):
        app.choose(next(n for n in app.nodes if n.get('members')))
        assert len(app.group_path)<10,'Drill-down must terminate'
    assert all(n['id'] in group['members'] for n in app.nodes)
    app.back_group()
    app.overview()
    assert {n['id'] for n in app.nodes}==overview_ids
    from graph_groups import edge_style
    assert edge_style({'kind':'similarity','weight':.8})[1]>edge_style({'kind':'similarity','weight':.2})[1]
    assert root.title()=='K.V.A.S.I.R'
    assert float(root.tk.call('tk','scaling'))>0
    app.show_detail(node,record)
    assert record['text'] in app.info.get('1.0','end')
    old=app.info.cget('font')
    app.change_text(2)
    assert app.info.cget('font')!=old
    app.query.set('storage')
    assert app.matches
    assert all('storage' in (n['title']+' '+n.get('text','')).lower() for n in app.matches)
    app.query.set('')
    app.change_text(-2)
    app.selected=None
    app.draw()
    def check_clearance():
        boxes=app.rendered_label_boxes
        assert all(not overlaps(a,b,0) for i,a in enumerate(boxes) for b in boxes[i+1:]),'Labels overlap'
        assert all(not overlaps(a,b,0) for a in boxes for b in app.rendered_bubble_boxes),'Label intersects an orb or its glow'
    check_clearance()
    app.selected=node
    app.draw()
    check_clearance()
    app.query.set('storage')
    check_clearance()
    app.query.set('')
    for factor in [.45,1,2]:
        app.scale=factor
        app.draw()
        check_clearance()
    app.selected=None
    app.fit()
    assert app.canvas.find_withtag('orb'),'Missing wireframe orb sprites'
    report={'passed':True,'dpi_awareness':awareness,'dpi':app.dpi,'tk_scaling':float(root.tk.call('tk','scaling')),'visible_nodes':len(app.nodes),'visible_labels':len(app.rendered_label_boxes),'checks':['native window','read-only live graph','record details','text resizing','search','label-label clearance','label-orb and glow clearance','selection and search clearance','three zoom levels','wireframe orb rendering']}
    (ROOT/'data/kvasir-desktop-verification.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report))
    app.close()

if __name__=='__main__':main()
