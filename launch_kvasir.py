"""Reliable entry point for the native K.V.A.S.I.R desktop app."""
from pathlib import Path
import ctypes
import argparse
import traceback
ROOT=Path(__file__).resolve().parent

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ask',action='store_true',help='Open the local-answer conversation tab')
    args=parser.parse_args()
    from ai_data_memory.local_search import ensure_pipeline, ensure_search_service
    ensure_pipeline(ROOT/'data/memory.sqlite')
    ensure_search_service(ROOT/'data/memory.sqlite')
    from kvasir_desktop import main as desktop_main
    desktop_main(initial_tab='ask' if args.ask else 'search')

if __name__=='__main__':
    try:
        main()
    except BaseException:
        error=traceback.format_exc()
        log=ROOT/'data'/'kvasir-launch-error.log'
        log.parent.mkdir(parents=True,exist_ok=True)
        log.write_text(error,encoding='utf-8')
        ctypes.windll.user32.MessageBoxW(None,'K.V.A.S.I.R could not start.\n\n'+error+'\nLog: '+str(log),'K.V.A.S.I.R',0x10)
