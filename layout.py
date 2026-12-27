"""Community template. Keep the short keys stable when editing names or topics."""

import unicodedata


def room(key, topic=None, *, name=None):
    if topic is None:
        return dict(key=key, name=name or key.title(), type="voice")
    return dict(key=key, name=name or key, type="text", topic=topic)


def category(key, name, access, *rooms):
    return dict(key=key, name=name, access=access,
                channels=[dict(r, access=access) for r in rooms])


categories = [
    category("start", "01 • Start Here", "readOnly",
             room("welcome", "A quick tour and a few ways to join the conversation."),
             room("rules", "Read these before posting or joining voice chat."),
             room("announcements", "Important updates and community news from the team."),
             room("events", "Upcoming meetups, group activities and community calls.")),
    category("community", "02 • Community", "public",
             room("general", "What's on your mind today?"),
             room("introductions", "Say hello and share an interest. Keep personal details private."),
             room("media", "Photos, clips and recommendations. Give credit to the original creator."),
             room("off-topic", "Side conversations, quick polls and the occasional meme.")),
    category("participate", "03 • Get Involved", "public",
             room("hobbies", "From cooking to photography, find people who share your interests."),
             room("projects", "Show what you're working on, ask for feedback or find collaborators."),
             room("suggestions", "What would make this community better? Share one idea per message."),
             room("help", "Ask a question or lend a hand. Contact staff privately about sensitive issues.")),
    category("voice", "04 • Voice Chat", "public",
             room("lounge", name="Lounge"),
             room("study", name="Study & Focus")),
    category("staff", "05 • Staff", "staff",
             room("staff-chat", "Coordinate moderation, events and follow-ups."),
             room("discord-updates", "Community notices from Discord for the server team."),
             room("staff-voice", name="Staff Room")),
]

# Each {key} becomes a direct link to a freshly created channel.
welcome_posts = {
    "welcome": (
        "## Welcome! We're glad you're here.\n"
        "Start with {rules}. When you're ready, say hello in {introductions} or join {general}.\n\n"
        "**Looking for a conversation starter?** Tell us about a new interest in {hobbies} "
        "or share something you're making in {projects}.\n"
        "**Want to join in?** Check {events} for upcoming activities. "
        "If you need a hand, ask in {help}."
    ),
    "rules": (
        "## Community rules\n"
        "1. Treat people with respect. No harassment, hate speech, threats or bullying.\n"
        "2. Keep chat, voice and media appropriate for everyone. No explicit or graphic content.\n"
        "3. Protect privacy. Never share personal details, private conversations or login codes.\n"
        "4. No scams, spam, unsolicited advertising or suspicious downloads.\n"
        "5. Use the right channel and credit people when sharing their work.\n"
        "6. Follow Discord's Community Guidelines. Contact a moderator privately if something feels unsafe."
    ),
    "events": (
        "## Community calendar\n"
        "Upcoming activities will appear here with the date, time and how to join. "
        "Have an idea for a meetup, workshop or discussion? Tell us in {suggestions}."
    ),
}

ROLE_PREFIX = "Community · "


def role_name(role: dict, index: int) -> str:
    """Edit this rule to customize names. Index 0 is the highest editable role."""
    original = role["name"]
    name = original if original.startswith(ROLE_PREFIX) else ROLE_PREFIX + original
    if len(name) <= 100:
        return name
    # Avoid splitting a joined emoji or separating a letter from its accent.
    end = 99
    while end and ("\u200d" in name[end - 1:end + 1] or unicodedata.combining(name[end])):
        end -= 1
    return name[:end].rstrip() + "…"
