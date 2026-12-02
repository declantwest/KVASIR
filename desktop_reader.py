"""Read-only passage reading and exact-revision conversation navigation."""
import threading
from desktop_search import highlight_spans
from run_explorer import ROOT, connect


def conversation_passages(db, result):
    """Keep navigation pinned to the matched revision, including old revisions."""
    keys = [result.get(k) for k in ('passage_id', 'source_version_id', 'chat_id')]
    if not all(keys):
        raise ValueError('This result has no captured conversation to open.')
    selected = db.execute('''SELECT p.id FROM passages p
        JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
        WHERE p.id=? AND p.source_version_id=? AND s.chat_id=?''', keys).fetchone()
    if not selected:
        raise ValueError('The matching passage is unavailable in its source revision.')
    return [dict(r) for r in db.execute('''SELECT id,role,text,created_at,ordinal FROM passages
        WHERE source_version_id=? AND role NOT IN ('system','tool') ORDER BY ordinal,id''', (keys[1],))]


class ReaderMixin:
    def set_answer_sources(self,sources,question=''):
        listing=self.__dict__.get('answer_sources')
        if listing is None:return
        listing.set_sources(sources,question)
        toggle=self.__dict__.get('sources_toggle')
        if toggle is not None:toggle.configure(text=('Hide sources' if self.sources_expanded else 'Show sources')+' · '+str(len(listing.sources)))
        asking=self.search_tabs.select()==str(self.ask_panel)
        if asking and listing.sources:
            listing.pack(fill='x',before=self.reader_tools,pady=(8,0))
        else:listing.pack_forget()
        if not asking:return
        active=self.__dict__.get('active_passage')
        key=lambda item:(item.get('passage_id'),item.get('source_version_id'),item.get('capture_id')) if item.get('source_kind')=='browser' else (item.get('passage_id'),item.get('source_version_id'))
        if active and all(key(active)) and any(key(item)==key(active) for item in listing.sources):return
        self.clear_reader_selection()
        if listing.sources:
            self.write([('Answer sources\n','title'),(str(len(listing.sources))+' sources for the latest answer\n','meta'),('Select a source above or a citation in the conversation to read the exact original record.','')])
        else:self.write([('Sources\n','title'),('Source memories for your answer will appear here.','')])

    def clear_reader_selection(self):
        self.active_passage = None
        self.conversation_button.configure(state='disabled')
        self.passage_button.configure(state='disabled')

    def _reader_tags(self):
        self.info.tag_configure('query_match', background='#715330', foreground='#fff0ce')
        self.info.tag_configure('selected_passage', background='#304c56')

    def _highlight_body(self, text, offset):
        for start, end in highlight_spans(text, self.query.get()):
            self.info.tag_add('query_match', f'1.0+{offset+start}c', f'1.0+{offset+end}c')
        self.info.tag_raise('query_match')

    def show_passage(self, result):
        self.active_passage = result
        listing=self.__dict__.get('answer_sources')
        if listing is not None:listing.select_source(result)
        self._reader_tags()
        if result.get('source_kind')=='browser':
            from desktop_sources import load_browser_source,browser_card_parts,browser_page_link
            import sqlite3
            try:result=load_browser_source(result,getattr(self,'database_path',None))
            except (OSError,ValueError,sqlite3.Error):result=dict(result,original_unavailable=True)
            self.active_passage=result
            self.conversation_button.configure(state='disabled');self.passage_button.configure(state='disabled')
            parts=browser_card_parts(result)
            if not result.get('original_unavailable'):parts.append(('Create KVASIR task (review first)\n','browser_task'))
            self.write(parts);self.info.tag_configure('browser_link',foreground='#eda967',underline=True);self.info.tag_unbind('browser_link','<Button-1>')
            url=browser_page_link(result)
            if url:
                import webbrowser
                self.info.tag_bind('browser_link','<Button-1>',lambda e:webbrowser.open(url))
            self.info.tag_configure('browser_task',foreground='#eda967',underline=True);self.info.tag_unbind('browser_task','<Button-1>')
            if not result.get('original_unavailable'):
                def preview_task(event=None):
                    try:
                        from desktop_browser_tasks import open_task_preview
                        open_task_preview(self.winfo_toplevel(),result,database_path=getattr(self,'database_path',None))
                    except Exception as exc:self.status.set('Task preview unavailable: '+str(exc))
                self.info.tag_bind('browser_task','<Button-1>',preview_task)
            self.info.yview_moveto(0)
            return
        if result.get('source_kind')=='web':
            self.conversation_button.configure(state='disabled');self.passage_button.configure(state='disabled')
            url=result.get('source_uri','')
            self.write([((result.get('title') or 'Internet source')+'\n','title'),('INTERNET SOURCE · external, unverified\n','heading'),('Retrieved: '+str(result.get('created_at',''))+'\n','meta'),('This is a partial page excerpt, not a remembered user statement.\n\n','meta'),((result.get('text') or '')+'\n\n',''),('Open original website: '+url+'\n','web_link')])
            from urllib.parse import urlsplit
            try:valid=urlsplit(url).scheme=='https' and bool(urlsplit(url).hostname) and not urlsplit(url).username
            except ValueError:valid=False
            self.info.tag_configure('web_link',foreground='#eda967',underline=True)
            self.info.tag_unbind('web_link','<Button-1>')
            if valid:
                import webbrowser
                self.info.tag_bind('web_link','<Button-1>',lambda e:webbrowser.open(url))
            self.info.yview_moveto(0)
            return
        can_open = all(result.get(k) for k in ('chat_id','source_version_id','passage_id'))
        self.conversation_button.configure(state='normal' if can_open else 'disabled')
        self.passage_button.configure(state='disabled')
        parts = [((result.get('title') or 'Source passage')+'\n','title'), ('MATCHING PASSAGE\n','heading')]
        if result.get('original_unavailable'):parts.append(('Original stored passage unavailable. Showing the cached excerpt.\n','meta'))
        for label, key in (('Project','project_name'),('Speaker','role'),('Message date','created_at'),('Source updated','source_updated_at')):
            if result.get(key): parts.append((f'{label}: {result[key]}\n','meta'))
        if result.get('partial_source'): parts.append(('Partial capture: only stored messages are available.\n','meta'))
        if result.get('historical') or result.get('current') is False: parts.append(('Historical source revision.\n','meta'))
        for decision in result.get('decisions') or []:
            state=[]
            if decision.get('expired'):state.append('expired')
            if decision.get('superseded_by'):state.append('superseded')
            if decision.get('source_current') is False:state.append('historical source')
            if decision.get('active') is False and not state:state.append('inactive')
            status=' / '.join([decision.get('origin','unspecified'),decision.get('verification','unverified'),*state])
            if ' '.join(str(decision.get('text','')).split())==' '.join(str(result.get('text','')).split()):
                parts.append(('Recorded claim status: '+status.replace('_',' ')+'\n','meta'))
            else:parts.append((f"Recorded claim: {decision.get('text','')}\nStatus: {status}\n",'meta'))
        parts.append(('\n',''))
        offset = sum(len(text) for text, _ in parts)
        body = result.get('text') or ''
        parts.extend([(body+'\n',''), ('SOURCE\n','heading')])
        for label, key in (('Location','source_uri'),('Revision','source_version_id'),('Passage','passage_id')):
            if result.get(key): parts.append((f'{label}: {result[key]}\n','meta'))
        method = result.get('retrieval_method') or result.get('match_basis')
        if method: parts.append((f'Found by: {method}\n','meta'))
        parts.append(('Search matches locate evidence. Speaker roles and recorded verification apply only to their stated claims.\n','meta'))
        self.write(parts)
        self._highlight_body(body, offset)
        self.info.yview_moveto(0)

    def view_conversation(self):
        result = getattr(self, 'active_passage', None)
        if not result or not all(result.get(k) for k in ('chat_id','source_version_id','passage_id')): return
        self.detail_token += 1
        token = self.detail_token
        self.conversation_button.configure(state='disabled')
        self.status.set('Opening the stored conversation...')
        def work():
            try:
                with connect(ROOT/'data/memory.sqlite') as db: passages = conversation_passages(db, result)
                self.messages.put(('conversation', (token, result, passages)))
            except Exception as exc: self.messages.put(('reader_error', (token, str(exc))))
        threading.Thread(target=work, daemon=True).start()

    def return_to_passage(self):
        result = getattr(self, 'active_passage', None)
        if result:
            self.detail_token += 1
            self.show_passage(result)

    def show_conversation(self, result, passages):
        self.active_passage = result
        listing=self.__dict__.get('answer_sources')
        if listing is not None:listing.select_source(result)
        self._reader_tags()
        parts = [((result.get('title') or 'Conversation')+'\n','title'),('STORED CONVERSATION\n','heading'),
                 ('Showing the exact source revision that contains your match.\n','meta')]
        if result.get('partial_source'): parts.append(('Partial capture: stored messages may not include the entire original chat.\n','meta'))
        parts.append((f"Source: {result.get('source_uri','')}\nRevision: {result.get('source_version_id','')}\n",'meta'))
        offsets, selected = [], None
        offset = sum(len(text) for text, _ in parts)
        for passage in passages:
            matched = passage['id'] == result['passage_id']
            heading = '\n'+('MATCHED PASSAGE · ' if matched else '')+str(passage.get('role') or 'unknown')+' · '+str(passage.get('created_at') or 'Date unavailable')+'\n'
            parts.append((heading,'heading' if matched else 'meta'))
            offset += len(heading)
            body = passage.get('text') or ''
            offsets.append((body,offset))
            if matched: selected = (offset,offset+len(body))
            parts.append((body+'\n',''))
            offset += len(body)+1
        self.write(parts)
        for body, offset in offsets: self._highlight_body(body,offset)
        if selected:
            start,end = selected
            self.info.tag_add('selected_passage',f'1.0+{start}c',f'1.0+{end}c')
            self.info.tag_raise('query_match')
            self.info.mark_set('matched_passage',f'1.0+{start}c')
            self.info.see('matched_passage')
        self.conversation_button.configure(state='disabled')
        self.passage_button.configure(state='normal')
        self.status.set(f'{len(passages)} stored passages · matching passage highlighted')
