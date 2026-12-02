"""Absolute-path entry point for project lifecycle hooks."""
import sys
sys.dont_write_bytecode = True

if __name__ == '__main__':
    from ai_data_memory.hooks import main
    main()
