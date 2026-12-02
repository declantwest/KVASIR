"""Headless canvas contract checks; reusable by UI performance benchmarks."""
import sys
import threading
import queue
from contextlib import nullcontext
from collections import OrderedDict
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import kvasir_desktop as desktop


class FakeCanvas:
    def __init__(self):
        self.items={}
        self.created=0
        self.deleted=0
    def create(self,kind,*coords,**options):
        self.created+=1
        self.items[self.created]=[kind,coords,options]
        return self.created
    def create_line(self,*args,**kwargs):return self.create('line',*args,**kwargs)
    def create_image(self,*args,**kwargs):return self.create('image',*args,**kwargs)
    def create_text(self,*args,**kwargs):return self.create('text',*args,**kwargs)
    def create_rectangle(self,*args,**kwargs):return self.create('rectangle',*args,**kwargs)
    def coords(self,item,*coords):self.items[item][1]=coords
    def itemconfigure(self,item,**options):self.items[item][2].update(options)
    def delete(self,item):
        if item=='all':
            self.deleted+=len(self.items)
            self.items.clear()
        elif item in self.items:
            self.deleted+=1
            del self.items[item]
    def tag_lower(self,*args):pass
    def tag_raise(self,*args):pass
    def winfo_width(self):return 1600
    def winfo_height(self):return 1000
    def bbox(self,item):
        _,(x,y),opts=self.items[item]
        w=len(opts['text'])*7
        h=16
        anchor=opts['anchor']
        left=x if anchor=='w' else x-w if anchor=='e' else x-w/2
        top=y if anchor=='n' else y-h if anchor=='s' else y-h/2
        return left,top,left+w,top+h


class FakeImage:
    def __init__(self,radius):self.radius=radius
    def width(self):return (self.radius+max(6,round(self.radius*.25)))*2


class FakeWindow:
    def __init__(self):
        self.callbacks={}
        self.serial=0
        self.destroyed=False
    def after(self,delay,callback):
        self.serial+=1
        self.callbacks[self.serial]=(delay,callback)
        return self.serial
    def after_cancel(self,identity):self.callbacks.pop(identity,None)
    def run_frame(self):
        pending=[(key,callback) for key,(delay,callback) in self.callbacks.items() if delay==16]
        for key,callback in pending:
            self.callbacks.pop(key,None)
            callback()
    def run_idle(self):
        pending=list(self.callbacks.values())
        self.callbacks.clear()
        for _,callback in pending:callback()
    def destroy(self):self.destroyed=True


def make_app(count=8,app_class=desktop.App):
    app=app_class.__new__(app_class)
    app.canvas=FakeCanvas()
    app.canvas_items={}
    app.window=FakeWindow()
    app.closed=threading.Event()
    app.draw_after=None
    app.labels_simplified=False
    app.label_idle_after=None
    app.search_after=None
    app.native_icons=[]
    app.drag=None
    app.nodes=[{'id':str(i),'title':'Memory '+str(i),'type':'chat','text':''} for i in range(count)]
    app.edges=[{'source':str(i),'target':str(i+1),'kind':'similarity','weight':.4} for i in range(count-1)]
    app.positions={str(i):[120+(i%5)*260,140+(i//5)*220] for i in range(count)}
    app.scale=1
    app.pan=[0,0]
    app.ui_scale=1
    app.selected=None
    app.query=SimpleNamespace(get=lambda:'')
    app.match_node_ids=set()
    app.orb_images={}
    app.orb_cache=OrderedDict()
    app.label_font=app.label_bold=SimpleNamespace(measure=lambda text:len(text)*7)
    return app


def fake_sprites(module=desktop):
    return patch.multiple(module,render_orb=lambda kind,radius,*args:FakeImage(radius),
                          ImageTk=SimpleNamespace(PhotoImage=lambda image,**kwargs:image))


class DesktopRenderingTests(unittest.TestCase):
    def test_refresh_reuses_graph_and_updates_indexing_status(self):
        app=make_app(1)
        app.loading=False
        app.data={'nodes':app.nodes,'edges':[],'revision':'stable','input_revision':'input',
                  'indexing_status':{'coverage':{'indexed':1}}}
        app.messages=queue.Queue()
        def thread(*,target,**kwargs):return SimpleNamespace(start=target)
        with patch.object(desktop,'connect',return_value=nullcontext(object())), \
             patch.object(desktop,'graph',side_effect=lambda db,previous:dict(previous)) as build, \
             patch.object(desktop.threading,'Thread',side_effect=thread), \
             patch('ai_data_memory.local_search.indexing_status',return_value={'coverage':{'indexed':2}}):
            app.refresh()
        build.assert_called_once()
        self.assertIs(build.call_args.args[1],app.data)
        kind,payload=app.messages.get_nowait()
        self.assertEqual(kind,'graph')
        self.assertEqual(payload['revision'],'stable')
        self.assertEqual(payload['indexing_status']['coverage']['indexed'],2)
        self.assertEqual(app.data['indexing_status']['coverage']['indexed'],1)

    def test_offscreen_nodes_skip_sprites_and_reenter_without_stale_items(self):
        app=make_app(3)
        app.positions={'0':[120,140],'1':[-500,140],'2':[2200,140]}
        app.edges=[]
        with fake_sprites(),patch.object(app,'orb_image',wraps=app.orb_image) as images:
            app.draw()
            self.assertEqual(images.call_count,1)
            self.assertEqual({key[1] for key in app.canvas_items if key[0]=='orb'},{'0'})
            app.pan=[600,0]
            app.draw()
            self.assertEqual({key[1] for key in app.canvas_items if key[0]=='orb'},{'0','1'})
            self.assertIs(app.hit(100,140),app.nodes[1])
            app.pan=[-1000,0]
            app.draw()
            self.assertEqual({key[1] for key in app.canvas_items if key[0]=='orb'},{'2'})
            self.assertEqual(set(app.canvas.items),set(app.canvas_items.values()))

    def test_viewport_retains_partial_orbs_and_crossing_edges(self):
        app=make_app(3)
        app.positions={'0':[-25,140],'1':[-100,500],'2':[1800,500]}
        app.edges=[{'source':'1','target':'2','kind':'similarity','weight':.4}]
        with fake_sprites():app.draw()
        self.assertIn(('orb','0'),app.canvas_items)
        self.assertEqual(sum(key[0]=='edge' for key in app.canvas_items),1)
        self.assertTrue(desktop.segment_visible((-100,500,1800,500),1600,1000))
        self.assertFalse(desktop.segment_visible((-100,-100,1800,-100),1600,1000))
        self.assertFalse(desktop.segment_visible((-100,10,10,-100),1600,1000))
        self.assertTrue(desktop.segment_visible((0,0,0,0),1600,1000))

    def test_zoom_sprite_cache_reuses_nearby_and_returned_sizes(self):
        app=make_app(1)
        with fake_sprites(), patch.object(desktop,'render_orb',side_effect=lambda kind,radius,*args:FakeImage(radius)) as render:
            app.draw()
            first=app.orb_images.copy()
            app.scale=1.02
            app.draw()
            self.assertEqual(render.call_count,1)
            self.assertEqual(app.node_radius(app.nodes[0]),28)
            app.scale=2
            app.draw()
            self.assertEqual(render.call_count,2)
            app.scale=1
            app.draw()
            self.assertEqual(render.call_count,2)
            self.assertEqual(app.orb_images,first)
            self.assertIs(app.hit(120+29,140),app.nodes[0])
            self.assertIsNone(app.hit(120+33,140))

    def test_sprite_cache_is_bounded_and_displayed_images_stay_pinned(self):
        app=make_app(1)
        with fake_sprites(),patch.object(desktop,'ORB_CACHE_LIMIT',2):
            app.draw()
            visible=next(iter(app.orb_images.values()))
            for radius in (40,48,56):app.orb_image(('chat',radius,0,False))
            self.assertEqual(len(app.orb_cache),2)
            self.assertIn(visible,app.orb_images.values())
            self.assertIs(app.canvas.items[app.canvas_items['orb','0']][2]['image'],visible)
            app.scale=2
            app.draw()
            self.assertEqual(app.rendered_bubble_boxes[0],(170,210,310,350))

    def test_drag_burst_coalesces_and_uses_latest_geometry(self):
        app=make_app()
        app.draw=Mock()
        app.drag=[None,0,0,0]
        for x in range(1,101):app.move(SimpleNamespace(x=x,y=x*2))
        app.draw.assert_not_called()
        self.assertEqual(len(app.window.callbacks),1)
        self.assertEqual(next(iter(app.window.callbacks.values()))[0],16)
        self.assertEqual(app.pan,[100,200])
        app.window.run_frame()
        app.draw.assert_called_once()
        self.assertIsNone(app.draw_after)
        app.request_draw()
        self.assertEqual(len(app.window.callbacks),1)

    def test_release_flushes_last_frame_and_close_cancels_callbacks(self):
        app=make_app()
        with fake_sprites():
            app.drag=[None,0,0,0]
            app.move(SimpleNamespace(x=30,y=20))
            app.release(SimpleNamespace(x=30,y=20))
        self.assertEqual(app.window.callbacks,{})
        self.assertIsNone(app.drag)
        self.assertEqual(app.canvas.items[app.canvas_items['orb','0']][1],(150,160))
        app.request_draw()
        app.search_after=app.window.after(300,lambda:None)
        app.close()
        self.assertEqual(app.window.callbacks,{})
        self.assertTrue(app.window.destroyed)
        app.request_draw()
        self.assertEqual(app.window.callbacks,{})

    def test_zoom_burst_updates_geometry_before_single_frame(self):
        app=make_app()
        app.draw=Mock()
        for _ in range(4):app.zoom(SimpleNamespace(x=200,y=100,delta=120))
        self.assertAlmostEqual(app.scale,1.15**4)
        self.assertAlmostEqual(app.pan[0],200*(1-app.scale))
        self.assertEqual(len(app.window.callbacks),2)
        app.window.run_frame()
        app.draw.assert_called_once()

    def test_drag_defers_collision_layout_and_restores_retained_labels(self):
        app=make_app()
        with fake_sprites():
            app.draw()
            initial=dict(app.canvas_items)
            app.drag=[None,0,0,0]
            app.move(SimpleNamespace(x=20,y=10))
            with patch.object(desktop,'overlaps',side_effect=AssertionError('interaction collision layout')):
                app.window.run_frame()
            self.assertEqual(app.rendered_label_boxes,[])
            self.assertTrue(app.labels_simplified)
            for key,item in app.canvas_items.items():
                if key[0] in ('label','halo'):
                    self.assertEqual(app.canvas.items[item][2]['state'],'hidden')
            self.assertEqual(initial,app.canvas_items)
            app.release(SimpleNamespace(x=20,y=10))
            self.assertFalse(app.labels_simplified)
            self.assertTrue(app.rendered_label_boxes)
            self.assertIsNone(app.selected)
            for box in app.rendered_label_boxes:
                self.assertFalse(any(desktop.overlaps(box,b,0) for b in app.rendered_bubble_boxes))

    def test_zoom_idle_restores_labels_and_close_cancels_idle(self):
        app=make_app()
        with fake_sprites():
            app.draw()
            app.zoom(SimpleNamespace(x=200,y=100,delta=120))
            previous=app.label_idle_after
            app.zoom(SimpleNamespace(x=200,y=100,delta=-120))
            self.assertNotIn(previous,app.window.callbacks)
            with patch.object(desktop,'overlaps',side_effect=AssertionError('interaction collision layout')):
                app.window.run_frame()
            self.assertEqual(app.rendered_label_boxes,[])
            app.window.run_idle()
            self.assertFalse(app.labels_simplified)
            self.assertTrue(app.rendered_label_boxes)
            self.assertIsNone(app.label_idle_after)
            app.zoom(SimpleNamespace(x=200,y=100,delta=120))
            app.close()
            self.assertEqual(app.window.callbacks,{})

    def test_pan_and_selection_retain_objects_and_update_geometry(self):
        app=make_app()
        with fake_sprites():
            app.draw()
            initial=dict(app.canvas_items)
            created=app.canvas.created
            app.pan=[20,10]
            app.selected=app.nodes[0]
            app.draw()
        self.assertEqual(initial,app.canvas_items)
        self.assertEqual(created,app.canvas.created)
        self.assertEqual(app.canvas.deleted,0)
        self.assertEqual(app.canvas.items[initial['orb','0']][1],(140,150))
        for i,box in enumerate(app.rendered_label_boxes):
            self.assertFalse(any(desktop.overlaps(box,b,0) for b in app.rendered_label_boxes[i+1:]))
            self.assertFalse(any(desktop.overlaps(box,b,0) for b in app.rendered_bubble_boxes))

    def test_removed_nodes_and_edges_leave_no_stale_items(self):
        app=make_app()
        with fake_sprites():
            app.draw()
            app.nodes=app.nodes[:1]
            app.edges=[]
            app.draw()
        self.assertTrue(all(key[1]=='0' for key in app.canvas_items))
        self.assertEqual(set(app.canvas.items),set(app.canvas_items.values()))

    def test_labels_hidden_when_no_candidate_fits(self):
        app=make_app(1)
        with fake_sprites():
            app.draw()
            app.canvas.winfo_width=lambda:70
            app.positions['0']=[35,140]
            app.draw()
        self.assertEqual(app.rendered_label_boxes,[])
        for kind in ('label','halo'):
            self.assertEqual(app.canvas.items[app.canvas_items[kind,'0']][2]['state'],'hidden')


if __name__=='__main__':unittest.main()
