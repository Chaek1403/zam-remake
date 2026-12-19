"""Owner and document boundaries shared by adapters."""


def owner_command(outgoing, sender, owner):
    return bool(outgoing and owner is not None and sender == owner)


def same_album(original, candidate):
    return bool(candidate and original.grouped_id
                and candidate.grouped_id == original.grouped_id
                and candidate.chat_id == original.chat_id
                and candidate.sender_id == original.sender_id)
