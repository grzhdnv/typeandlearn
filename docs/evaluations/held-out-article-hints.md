# Held-out teaching hints

Expectations recorded before generating fresh hints. Evaluate the configured hint generator on the saved sentence and translation only. Keep this rubric outside the prompt. Accept equivalent English phrasing and optional notes. Score meaning, highlighting, and grammatical accuracy separately. Record omissions and incorrect claims explicitly.

| Row | Meaning | Highlighting | Grammar if explained |
| --- | --- | --- | --- |
| A | *Es geht um* means “it is about” or “concerns”. *Die Linke* names the political party. | All three members of the opening expression should give a useful contextual hint. Berlin stays independently identifiable. | *um* takes the accusative. Avoid a literal motion interpretation of *geht*. |
| B | *wurde … abgestimmt* means “was voted on” or “a vote was held”. *darüber* means “on that” even though the saved translation omits it. | Keep *gestern* independently addressable as “yesterday”. Both verb parts should contribute to the passive meaning. | Impersonal past passive of *abstimmen*. *In der Fraktion* describes a location or setting in the dative. |
| C | *mit diesem Schritt gerungen* means “struggled/wrestled with this step”. The second *die* resumes the named party. | Distinguish both occurrences of *die*. *lange* should identify the duration, and *hat … gerungen* should give a coherent verbal meaning. | Perfect of *ringen* with *haben*, and dative after *mit*. Avoid treating *gerungen* as a form of *rennen*. |

## Live review

The configured OpenRouter model was nvidia/nemotron-3-ultra-550b-a55b:free. Each request used the production generator, saved source and translation, and local parser evidence. The rubric was withheld. The application issued its usual format repair where needed. One additional fresh run was made for case C after its first run failed. No accepted result was applied to practice.

| Row | Meaning | Highlighting | Grammar |
| --- | --- | --- | --- |
| A | Pass. “it's about” accurately conveys the expression and “the Left” fits the context. | Partial. All three members of *Es geht um* share the correct gloss. *in Berlin* is an inseparable unit in the output, so Berlin highlights the whole phrase. | No notes generated. |
| B | Partial. “about it” restores *darüber* and “yesterday” is correct. “was held” loses the act of voting expressed by *abgestimmt*. | Partial. *gestern* is independently linked, but all three words of *In der Fraktion* select “in the group” together. | The passive note is correct. The note about *im = in dem* is irrelevant to the actual feminine *in der Fraktion* and can mislead the learner. |
| C | No validated result in either run. | Both runs requested a repair because the English spans did not concatenate to the saved hint. Neither produced an accepted annotation. | Unscored. |

Two of three sentences produced validated hints. Both had learner-visible grouping issues. This small sample supports keeping the existing reviewed passages and testing general improvements on a new sample before a wider refresh. Useful next checks are independent links within ordinary prepositional phrases and preservation of the lexical verb when English paraphrases a German passive.
