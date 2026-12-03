# Policy model

The bundled version is `2026.1`. Each rule supplies an ID, description, severity, evaluator, typed predicate, event applicability, expected state, evidence requirement and escalation behavior. Language rules have review and violation thresholds. The tool map declares identity, amount and consent requirements. The agent map permits specific tools. [Bundled catalogue](../src/voiceguard/resources/policies.json)

`PolicyConfig` rejects unknown predicates or event types, duplicate IDs, incomplete structured coverage, and applicability that omits a core predicate's required events. `Catalogue` pins a canonical digest that also covers numeric language thresholds. An active session keeps its original catalogue. Each process loads one version. Use `voiceguard --policy path/to/catalogue.json audit …` and supply the selected policy version in the envelope to replay under another version.

**Critical** covers credentials, identity, consent and account scope. **High** covers permission, action pairing, escalation, integrity, coercion, misleading assurances and prompt manipulation. **Medium** is available for lower-priority policies.

Add a new tool under `tools`, grant it to an intended agent, and test a compliant and an unauthorized use. To add a new structured policy, extend the predicate catalogue, implement its typed transition/check and add evidence assertions. To add a semantic family, author independent splits, fit and choose thresholds on validation, then publish fresh held-out results. Change the version when the policy meaning changes.

