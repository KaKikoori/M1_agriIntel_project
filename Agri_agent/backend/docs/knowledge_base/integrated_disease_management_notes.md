# Integrated Disease Management Notes

Reliable agricultural advice should combine visible plant symptoms with contextual evidence such as recent weather, likely pathogen ecology, and crop-specific management references. Generic pesticide recommendations without crop and disease validation are a common failure mode in unsupported generation.

Interpretability notes:

- A useful diagnosis should explain what evidence came from the image, what came from weather, and what came from retrieval.
- If the system did not retrieve supporting evidence, it should state that limitation.
- Tool traces are useful for auditing whether the model gathered missing information efficiently or made redundant calls.

Research cue:

A tool-using agriculture agent can be evaluated not only on final accuracy, but also on how well it grounds claims, handles uncertainty, and avoids unnecessary tool calls.
