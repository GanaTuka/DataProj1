"""Local configuration only: no network, no credential logging."""
import os
from pathlib import Path

GEMINI_BACKEND = 'basket3x3.backends.gemini:create_backend'
PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_KEYS = ('BASKET3X3_BACKEND','GEMINI_API_KEY','GOOGLE_API_KEY','GEMINI_MODEL',
               'GEMINI_VIDEO_FPS','GEMINI_MAX_VIDEO_SECONDS','GEMINI_MAX_OUTPUT_TOKENS')


def load_local_environment(path=None):
    path = Path(path) if path is not None else PROJECT_ROOT / '.env'
    if path.is_file():
        try:
            from dotenv import dotenv_values
        except ImportError:
            raise ValueError('Install the gemini extra to read .env, or export configuration in your shell') from None
        # No shell expansion; existing process environment takes precedence.
        for name,value in dotenv_values(path,interpolate=False).items():
            if name in CONFIG_KEYS and value is not None:os.environ.setdefault(name,value)
    os.environ.setdefault('BASKET3X3_BACKEND',GEMINI_BACKEND)
