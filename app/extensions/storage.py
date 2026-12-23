from app.extensions.database import get_db


def get_supabase_client():
    """Return the initialized Supabase client."""
    return get_db()
