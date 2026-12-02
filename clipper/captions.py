def x_caption(hook, speaker, quotes):
    """Quote-led X caption: one-sentence hook, then verbatim quotes with speaker labels (quotes are copied from the transcript)."""
    body = "\n\n".join(f'{speaker}: "{q.strip()}"' for q in quotes)
    return f"{hook.strip()}\n\n{body}"
