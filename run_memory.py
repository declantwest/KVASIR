"""Entry point that also works when launched outside the project directory."""
import sys
sys.dont_write_bytecode = True
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, 'reconfigure'):
        stream.reconfigure(encoding='utf-8')

if __name__ == '__main__':
    from ai_data_memory.cli import main
    main()
