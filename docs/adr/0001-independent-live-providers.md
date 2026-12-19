# Keep GPT Live and Gemini Live session logic independent

Gemini Live reports interruptions and turn completion alongside audio chunks. The GPT Live integration in [draft #3542](https://github.com/ai-shifu/ai-shifu/pull/3542) receives a separate audio stream and timed captions that can arrive out of order. Each provider owns its connection, speech boundaries, playback and recovery logic so changes to one cannot silently change how the other interprets a conversation.

The trade-off is that some lifecycle logic may appear twice. We accept that cost to let each provider tune its timing and interruption handling independently while presenting the same Start, microphone mute and End actions.
