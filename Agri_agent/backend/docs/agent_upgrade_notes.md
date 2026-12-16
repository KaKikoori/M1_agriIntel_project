# Agent Upgrade Notes

## Old Pipeline Architecture

The original backend followed a fixed sequence:

1. Receive plant images, notes, language, plant name, and optional location.
2. Force a weather API request whenever coordinates are available.
3. Inject the weather text directly into one multimodal prompt.
4. Ask the LLM for a single final diagnosis JSON.
5. Validate the JSON and persist the diagnosis.

This design already provided a working multimodal diagnosis flow, but the evidence path was fixed by the backend. The model could not decide what information was missing, could not request additional support, and could not expose an interpretable tool-use trace.

## New Agent Architecture

The upgraded backend introduces three explicit diagnosis modes:

- `single_shot`: images plus notes only, no tools, no injected weather.
- `pipeline`: the original fixed-context baseline, with backend-enforced weather injection.
- `agent`: a tool-using multimodal diagnosis agent that follows a plan-act-observe loop.

The `agent` mode now works as:

1. The backend sends multimodal input plus tool availability to the model.
2. The model decides whether it already has enough evidence or needs one tool call.
3. The backend executes the requested tool and appends the observation.
4. The loop repeats for up to a small, interpretable number of iterations.
5. The backend requests a final structured diagnosis with evidence, uncertainty, and trace summaries.

This keeps the frontend API stable while making the backend a controlled experimental framework for comparing static prompting against selective external grounding.

## Why This Is An Algorithmic Upgrade, Not Only Prompt Engineering

### Static context injection vs dynamic information acquisition

The old pipeline always injected the same type of extra context. The new agent selectively acquires missing information by deciding whether weather, curated agriculture references, or web snippets are actually needed for the current case.

### Single-shot generation vs iterative plan-act-observe reasoning

The old system produced the answer in one pass. The new system uses an explicit planner loop: inspect the case, decide whether evidence is missing, call one tool, observe the result, and update the next decision. This is an algorithmic control policy, not just a longer prompt.

### Unsupported generation vs retrieval-grounded diagnosis

The old system could still produce unsupported treatment advice because only fixed weather context was available. The new design adds retrieval channels that can ground treatment and management recommendations in curated agriculture notes or future web-search providers.

### Opaque output vs interpretable tool trace

The old system only exposed the final diagnosis. The new design records concise public tool rationales, tool order, tool failures, and stop conditions so the evidence path is inspectable and comparable across runs.

## Experimental Comparison Settings

The backend now supports three controlled settings under the same route and output contract:

### `single_shot`

- Inputs: images, notes, plant name, language.
- External evidence: none.
- Purpose: baseline for unsupported multimodal generation.

### `pipeline`

- Inputs: images, notes, plant name, language, optional coordinates.
- External evidence: forced weather injection only.
- Purpose: baseline for fixed-context grounded prompting.

### `agent`

- Inputs: images, notes, plant name, language, optional coordinates.
- External evidence: model-selected weather, local agriculture KB, and pluggable web search.
- Purpose: evaluate whether selective tool use reduces hallucination and improves uncertainty handling.

## Suggested Evaluation Dimensions

### Grounding quality

Measure whether disease claims and recommendations are visibly linked to weather context, KB passages, or external sources rather than being unsupported assertions.

### Unsupported-claim / hallucination rate

Track how often the system makes disease or treatment claims that cannot be supported by the image evidence, supplied notes, or retrieved grounding evidence.

### Treatment recommendation reliability

Check whether recommended actions are species-appropriate, disease-appropriate, and aligned with retrieved references rather than generic pesticide suggestions.

### Uncertainty handling / calibration

Inspect whether the system acknowledges ambiguity, lowers confidence when evidence is weak, and uses uncertainty notes instead of over-confident answers.

### Tool efficiency and redundancy

Count tool calls, repeated tool calls, failed calls, and whether each call materially improves grounding. The goal is not to maximize tool use, but to use tools selectively and non-redundantly.

### Interpretability of tool trace

Evaluate whether the trace explains why tools were used, what was observed, and why the loop stopped. This matters for advisor presentation and qualitative case-study analysis.

## Advisor-Friendly Positioning Against Existing Agriculture AI

### CV-only disease classification

Standard computer-vision systems usually map an image directly to a class label. They are often efficient for closed-set benchmarks, but they do not dynamically gather missing context, justify treatment advice, or represent uncertainty in a grounded way.

### Fixed-context multimodal diagnosis

Many multimodal LLM systems improve over CV-only classification by combining images with text or weather. However, they still operate with a backend-defined evidence bundle and cannot adapt their retrieval behavior to each case.

### Tool-using agriculture agents

Tool-using agents go further by allowing the model to decide when and how to retrieve supporting evidence. This introduces a reasoning policy over evidence acquisition, not just richer prompt content.

### Where this project fits and differs

This project sits between a practical end-to-end SaaS system and a research prototype. It preserves the working frontend and database pipeline, but upgrades the backend into a method-comparison platform that can evaluate:

- static multimodal generation
- fixed weather-grounded prompting
- retrieval-grounded tool-using diagnosis

Its main contribution is not a new crop classifier. It is the controlled transition from static prompting to interpretable, tool-augmented multimodal diagnosis with experimental comparability built into the architecture.

## Example Request / Response Flow

### `single_shot` flow

Request:

```text
POST /api/diagnose/
files=leaf1.jpg, leaf2.jpg
notes=Brown lesions on lower leaves.
plant_name=Tomato
lang=en
mode=single_shot
```

Behavior:

1. Backend sends images and notes directly to the LLM.
2. No weather or retrieval tools are used.
3. Backend returns legacy diagnosis fields plus `mode_used=single_shot`.

### `pipeline` flow

Request:

```text
POST /api/diagnose/
files=leaf1.jpg, leaf2.jpg
notes=Brown lesions after several rainy days.
plant_name=Tomato
lang=en
lat=34.26
lng=108.95
mode=pipeline
```

Behavior:

1. Backend fetches weather history.
2. Backend injects weather into one final prompt.
3. Backend returns diagnosis plus weather summary and a short fixed-context trace.

### `agent` flow

Request:

```text
POST /api/diagnose/
files=leaf1.jpg, leaf2.jpg
notes=Brown lesions after several rainy days.
plant_name=Tomato
lang=en
lat=34.26
lng=108.95
mode=agent
```

Behavior:

1. Model sees tool availability and may request weather first.
2. Backend executes weather and returns the observation.
3. Model may request KB search to validate treatment advice.
4. Backend appends the observation and asks for the final diagnosis.
5. Response includes the legacy fields plus `source_grounding_summary`, `uncertainty_notes`, and `tool_trace_summary`.

## Implementation-Ready Evaluation Outputs

For each diagnosis case, the backend now makes it straightforward to log:

- `mode_used`
- tool order
- total number of tool calls
- redundant tool calls
- failed tool calls
- weather context used
- external source list
- source grounding summary
- uncertainty notes
- final diagnosis and treatment recommendation

This supports both quantitative summaries and qualitative case studies.

## Future Tool Extensions

The current design intentionally leaves space for additional grounding tools:

- vector retrieval over larger crop-disease corpora
- region-specific extension service databases
- pesticide regulation or label-validation tools
- phenology / seasonality tools
- farm management history tools
- local language document retrieval

The key point is that the architecture now treats evidence acquisition as part of the diagnosis algorithm itself.
