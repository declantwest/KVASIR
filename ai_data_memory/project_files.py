"""Explicit project-folder reading and verified local drafts; never changes originals."""
import hashlib,json,os,re,stat,uuid
from datetime import datetime,timezone
from pathlib import Path
from .models import ROOT,confined_path
TEXT_EXTENSIONS={'.txt','.md','.rst','.csv','.tsv','.json','.toml','.yaml','.yml','.py','.js','.ts','.tsx','.jsx','.html','.css','.xml','.sql','.ini','.cfg','.log'}
SKIP_NAMES={'.git','.codex','.agents','.aws','.ssh','.venv','venv','node_modules','__pycache__','cache','caches','logs','backups','runtime','secrets'}
MAX_BYTES=2_000_000
MAX_SCAN=3000

def _now():return datetime.now(timezone.utc).isoformat()
def _hash(value):return hashlib.sha256(value).hexdigest()
def _project(value):
    if not isinstance(value,str) or not value.strip() or len(value)>200:raise ValueError('Choose one project first.')
    return value.strip()
def _safe_parts(path):
    p=Path(path).absolute()
    if '..' in p.parts:raise ValueError('Parent traversal is not allowed.')
    for item in [p,*p.parents]:
        if not item.exists() and not item.is_symlink():continue
        info=item.lstat()
        if item.is_symlink() or getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024):raise ValueError('Symbolic links and junctions are not allowed in project paths.')
    return p.resolve()
def _hidden(path):return any(part.lower() in SKIP_NAMES or part.startswith('.') for part in path.parts) or bool(re.search(r'(?:^|[._-])(secret|credentials|password|token|private[-_]?key)(?:[._-]|$)',path.name,re.I))
def _refs(sources):
    if sources is None:return []
    if not isinstance(sources,list) or len(sources)>100:raise ValueError('Provide at most 100 source references.')
    result=[]
    for source in sources:
        if not isinstance(source,dict):raise ValueError('Source references must be objects.')
        ref={k:source[k] for k in ('passage_id','source_id','source_version_id','source_uri','source_kind','path','sha256','citation_id','project_id') if k in source}
        if not ref or not (ref.get('passage_id') and ref.get('source_version_id') or ref.get('path') and ref.get('sha256')):raise ValueError('Each source needs passage/revision IDs or a file path/hash.')
        if any(not isinstance(v,str) or len(v)>4000 for v in ref.values()):raise ValueError('Invalid source reference value.')
        result.append(ref)
    return result

def _atomic(path,payload):
    path.parent.mkdir(parents=True,exist_ok=True);stage=path.with_name('.tmp-'+uuid.uuid4().hex[:12]);data=json.dumps(payload,ensure_ascii=False,indent=2).encode('utf-8')
    try:
        with stage.open('xb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(stage,path)
        if path.read_bytes()!=data:raise OSError('Saved metadata read-back mismatch.')
    finally:
        if stage.exists():stage.unlink()

class ProjectFiles:
    def __init__(self,root=None):self.root=confined_path(_safe_parts(root or ROOT/'data/project-files'))
    def _folder(self,project_id):return self.root/_hash(_project(project_id).encode('utf-8'))[:24]
    def connect(self,project_id,folder):
        project_id=_project(project_id)
        if not isinstance(folder,(str,Path)) or not Path(folder).is_absolute():raise ValueError('Choose an absolute folder path.')
        location=_safe_parts(folder)
        if not location.is_dir():raise ValueError('Choose an existing folder.')
        if any(part.lower() in SKIP_NAMES for part in location.parts) or _hidden(Path(location.name)):raise ValueError('Hidden, cache, runtime or sensitive folders cannot be connected.')
        identity=_hash(os.path.normcase(str(location)).encode('utf-8'));path=self._folder(project_id)/'connections'/(identity[:24]+'.json')
        _safe_parts(path)
        if path.exists():return json.loads(path.read_text(encoding='utf-8'))
        result=dict(id=identity,project_id=project_id,folder=str(location),connected_at=_now(),access='read_only',explicit_selection=True);_atomic(path,result);return result
    def connections(self,project_id):
        project_id=_project(project_id);folder=self._folder(project_id)/'connections';output=[]
        for path in sorted(folder.glob('*.json')):
            _safe_parts(path);value=json.loads(path.read_text(encoding='utf-8'))
            if value.get('project_id')!=project_id:raise ValueError('Connection project mismatch.')
            output.append(value)
        return output
    def _resolve(self,project_id,path):
        candidate=Path(path)
        if not candidate.is_absolute():raise ValueError('Use an absolute file path returned by Find files.')
        target=_safe_parts(candidate)
        for connection in self.connections(project_id):
            base=_safe_parts(connection['folder'])
            if target!=base and base in target.parents:
                relative=target.relative_to(base)
                if _hidden(relative):raise ValueError('Hidden, cache or sensitive files are excluded.')
                return target,connection
        raise ValueError("File is outside this project's explicitly connected folders.")
    def find(self,project_id,query='',limit=30):
        project_id=_project(project_id)
        if not isinstance(query,str) or len(query)>500:raise ValueError('Search text must be at most 500 characters.')
        if type(limit) is not int or not 1<=limit<=100:raise ValueError('Limit must be from 1 to 100.')
        words=query.casefold().split();found=[];seen=set();scanned=0
        for connection in self.connections(project_id):
            base=_safe_parts(connection['folder'])
            for current,dirs,files in os.walk(base,followlinks=False):
                scanned+=1
                if scanned>MAX_SCAN:return found
                current=Path(current);safe_dirs=[]
                for name in sorted(dirs):
                    child=current/name
                    if _hidden(child.relative_to(base)):continue
                    try:_safe_parts(child)
                    except (OSError,ValueError):continue
                    safe_dirs.append(name)
                dirs[:]=safe_dirs
                for name in sorted(files):
                    scanned+=1
                    if scanned>MAX_SCAN:return found
                    path=current/name;relative=path.relative_to(base)
                    if path.suffix.lower() not in TEXT_EXTENSIONS or _hidden(relative) or not all(w in str(relative).casefold() for w in words):continue
                    try:
                        resolved,_=self._resolve(project_id,path);info=resolved.stat()
                        if info.st_size>MAX_BYTES or str(resolved) in seen:continue
                    except (OSError,ValueError):continue
                    seen.add(str(resolved));found.append(dict(path=str(resolved),relative_path=str(relative),project_id=project_id,connection_id=connection['id'],bytes=info.st_size,modified_at=datetime.fromtimestamp(info.st_mtime,timezone.utc).isoformat(),source_kind='project_file'))
                    if len(found)>=limit:return found
        return found
    def read(self,project_id,path,max_chars=20000):
        project_id=_project(project_id)
        if type(max_chars) is not int or not 1<=max_chars<=100000:raise ValueError('Read limit must be from 1 to 100000 characters.')
        target,connection=self._resolve(project_id,path)
        if target.suffix.lower() not in TEXT_EXTENSIONS:raise ValueError('Unsupported file type. Connect plain text or source-code files.')
        if not target.is_file():raise ValueError('Choose a file, not a folder.')
        with target.open('rb') as stream:raw=stream.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError('File exceeds the 2 MB read limit.')
        if b'\x00' in raw:raise ValueError('Binary files are not supported.')
        try:text=raw.decode('utf-8-sig')
        except UnicodeDecodeError:raise ValueError('File must contain UTF-8 text.') from None
        self._resolve(project_id,target);digest=_hash(raw);identity=_hash(str(target).encode('utf-8'))
        return dict(path=str(target),title=target.name,text=text[:max_chars],sha256=digest,truncated=len(text)>max_chars,total_chars=len(text),project_id=project_id,connection_id=connection['id'],source_kind='project_file',role='unknown',source_id=identity,source_version_id=digest,passage_id=_hash((identity+digest).encode('utf-8')),source_uri=target.as_uri(),read_at=_now(),verification='unverified',authority='file_content',untrusted_evidence=True)
    def save_draft(self,project_id,title,content,*,sources=None):
        project_id=_project(project_id)
        if not isinstance(title,str) or not title.strip() or len(title)>200:raise ValueError('Draft title must be 1 to 200 characters.')
        if not isinstance(content,str) or not content.strip() or len(content)>200000:raise ValueError('Draft content must be 1 to 200000 characters.')
        references=_refs(sources)
        if any(ref.get('project_id') not in (None,project_id) for ref in references):raise ValueError('Draft sources must belong to the selected project.')
        folder=self._folder(project_id)/'drafts';_safe_parts(folder);folder.mkdir(parents=True,exist_ok=True);identity=uuid.uuid4().hex;path=folder/(identity+'.md')
        data=('# '+title.strip()+'\n\nGenerated draft — review against sources.\n\n'+content+'\n\nSources:\n'+''.join('- '+json.dumps(ref,ensure_ascii=False)+'\n' for ref in references)).encode('utf-8')
        try:
            with path.open('xb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
            if path.read_bytes()!=data:raise OSError('Draft read-back mismatch.')
            result=dict(id=identity,project_id=project_id,title=title.strip(),path=str(path),sha256=_hash(data),sources=references,created_at=_now(),verified=True,verification_scope='Saved bytes match read-back; content is not independently verified.',independent_evidence=False)
            _atomic(path.with_suffix('.json'),result);return result
        except Exception:
            # Remove only this newly created draft pair when no success was returned.
            for own in (path,path.with_suffix('.json')):
                if own.exists():own.unlink()
            raise
