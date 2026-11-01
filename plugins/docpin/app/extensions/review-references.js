import { renderedMathTextStatus } from "./math-presentation.js";

const languageNames = new Intl.DisplayNames(["en"], {type: "language", fallback: "none"});
export function reviewLanguageMatched(unit) {
  const languageTags = value => {
    if (!Array.isArray(value) || value.length > 8 || new Set(value).size !== value.length) {
      throw new Error("review_language_invalid");
    }
    const tags = value.map(tag => {
      if (typeof tag !== "string" || tag.length < 2 || tag.length > 64) {
        throw new Error("review_language_invalid");
      }
      try {
        const locale = new Intl.Locale(tag);
        const language = locale.language || "und";
        return {language, script: locale.script || "",
          known: !["und", "mul", "zxx"].includes(language)
            && languageNames.of(language) !== undefined};
      }
      catch { throw new Error("review_language_invalid"); }
    });
    return [...new Map(tags.map(tag => [`${tag.language}-${tag.script}`, tag])).values()];
  };
  const requested = languageTags(unit.requested_prose_languages);
  const actual = languageTags(unit.actual_prose_languages);
  const matches = (expected, observed) => expected.language === observed.language
    && (!expected.script || expected.script === observed.script);
  return requested.length > 0 && actual.length > 0
    && [...requested, ...actual].every(tag => tag.known)
    && requested.every(expected => actual.some(observed => matches(expected, observed)))
    && actual.every(observed => requested.some(expected => matches(expected, observed)));
}

export function finalReviewSamplingWire(parameters) {
  if (!parameters?.properties?.claims?.properties || !parameters.properties.units?.properties) return null;
  const wire = structuredClone(parameters);
  for (const unit of Object.values(wire.properties.units.properties)) {
    // Cross-field resolution consistency remains enforced by the canonical validator.
    delete unit.anyOf;
    if (unit.properties.defects && !unit.required.includes("defects")) unit.required.push("defects");
  }
  for (const claim of Object.values(wire.properties.claims.properties)) {
    if (claim.properties.obligation_ids) {
      claim.properties.obligation_ids.minItems = 0;
      claim.properties.obligation_ids.description = "Exact corrected bindings, or [] to keep the unchanged claim bindings.";
      claim.required.push("obligation_ids");
    }
  }
  if (wire.properties.additional_context) {
    wire.properties.additional_context = {type: "array", maxItems: 2, items: {
      type: "object", properties: {index: {type: "integer", minimum: 0, maximum: 1}, accepted: {type: "boolean"}},
      required: ["index", "accepted"], additionalProperties: false,
    }};
    wire.required.push("additional_context");
  }
  const nativeBounds = schema => {
    if (!schema || typeof schema !== "object") return;
    delete schema.uniqueItems;
    for (const value of Object.values(schema)) nativeBounds(value);
  };
  nativeBounds(wire);
  return {
    parameters: wire,
    encode(value) {
      const encoded = structuredClone(value);
      for (const claim of Object.values(encoded.claims || {})) {
        if (claim && typeof claim === "object" && !Array.isArray(claim)) claim.obligation_ids ??= [];
      }
      for (const unit of Object.values(encoded.units || {})) {
        if (unit && typeof unit === "object" && !Array.isArray(unit)) unit.defects ??= [];
      }
      if (wire.properties.additional_context) encoded.additional_context ??= [];
      return encoded;
    },
    decode(value) {
      const decoded = structuredClone(value);
      for (const claim of Object.values(decoded?.claims || {})) {
        if (Array.isArray(claim?.obligation_ids) && !claim.obligation_ids.length) delete claim.obligation_ids;
      }
      return decoded;
    },
  };
}

// Each table belongs to one immutable review input, never another draft or request.
export function reviewReferences(blocks, scopePlan, evidenceIds) {
  const tables = Object.freeze({
    claims: Object.freeze(blocks.flatMap(block => block.claims.map(claim => claim.id))),
    evidence: Object.freeze([...evidenceIds]),
    obligations: Object.freeze(scopePlan.flatMap(unit => (unit.obligations || []).map(item => item.id))),
    derivations: Object.freeze(scopePlan.flatMap(unit => (unit.derivations || []).map(item => item.id))),
  });
  if (Object.values(tables).some(ids => new Set(ids).size !== ids.length
    || ids.some(id => typeof id !== "string" || !id))) throw new Error("review_reference_table_invalid");
  const fields = {
    claim_id: tables.claims, covered_by_claim_ids: tables.claims, claim_ids: tables.claims,
    support_groups: tables.evidence, obligation_ids: tables.obligations,
    derivation_id: tables.derivations, derivation_ids: tables.derivations,
  };
  function reference(value, table, decode) {
    if (Array.isArray(value)) return value.map(item => reference(item, table, decode));
    const index = decode ? value : table.indexOf(value);
    if (!Number.isInteger(index) || index < 0 || index >= table.length) {
      throw new Error("review_reference_invalid");
    }
    return decode ? table[index] : index;
  }
  function translate(value, decode) {
    if (Array.isArray(value)) return value.map(item => translate(item, decode));
    if (!value || typeof value !== "object") return value;
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key,
      Object.hasOwn(fields, key) ? reference(item, fields[key], decode) : translate(item, decode),
    ]));
  }
  function schema(value, table = null) {
    if (!value || typeof value !== "object") return value;
    if (Array.isArray(value)) return value.map(item => schema(item, table));
    if (table && value.type === "string" && Array.isArray(value.enum)) {
      const indexes = value.enum.filter(id => id !== "__none__").map(id => reference(id, table, false));
      return indexes.length ? { type: "integer", enum: indexes } : { type: "integer", minimum: 0 };
    }
    const translated = Object.fromEntries(Object.entries(value).map(([key, item]) => [key,
      key === "properties" ? Object.fromEntries(Object.entries(item).map(([name, spec]) =>
        [name, schema(spec, Object.hasOwn(fields, name) ? fields[name] : null)])) : schema(item, table),
    ]));
    if (table && value.type === "array" && value.items?.type === "string"
      && Array.isArray(value.items.enum) && !value.items.enum.some(id => id !== "__none__")) {
      translated.maxItems = 0;
    }
    return translated;
  }
  function certificateWire(parameters) {
    const canonical = schema(parameters);
    const object = properties => ({type: "object", properties, required: Object.keys(properties), additionalProperties: false});
    const without = (spec, keys) => ({...spec,
      properties: Object.fromEntries(Object.entries(spec.properties).filter(([key]) => !keys.includes(key))),
      required: spec.required.filter(key => !keys.includes(key))});
    const languageMatched = reviewLanguageMatched;
    const claims = blocks.flatMap(block => block.claims);
    const claimSchema = canonical.properties.claims.items;
    const presentations = {
      not_required: {requires_typeset_math: false, typeset_math_complete: true},
      not_required_incomplete: {requires_typeset_math: false, typeset_math_complete: false},
      missing: {requires_typeset_math: true, typeset_math_complete: false},
      complete: {requires_typeset_math: true, typeset_math_complete: true},
    };
    const presentationIssue = (index, keyword) => {
      const error = new Error("review_mathematical_presentation_invalid");
      error.details = {issue: {path: ["claims", String(index), "presentation"], keyword}};
      return error;
    };
    const claim = object({
      supported: claimSchema.properties.supported,
      support_groups: claimSchema.properties.support_groups,
      scope_relation: {type: "string", enum: ["requested", "required_prerequisite", "optional"]},
      failure_detail: {type: "string", maxLength: 240},
      presentation: {type: "string", enum: Object.keys(presentations),
        description: "not_required: no math needed, complete; not_required_incomplete: no math needed, completeness reported false; missing: required math absent or incomplete; complete: required math present and complete. This verdict cannot change factual support or scope."},
    });
    claim.properties.obligation_ids = claimSchema.properties.obligation_ids;
    const noMath = claims.map(item => typeof item.text === "string" && !renderedMathTextStatus(item.text).hasMath);
    const claimSpecs = Object.fromEntries(claims.map((_, index) => [String(index), {
      ...structuredClone(claim),
      ...(noMath[index] ? {
        description: "This immutable claim has no typed math. Required math may be missing, never complete.",
        properties: {...structuredClone(claim.properties), presentation: {
          ...claim.properties.presentation, enum: Object.keys(presentations).filter(value => value !== "complete"),
        }},
      } : {}),
    }]));
    const derivationIndexes = canonical.properties.derivations?.items.properties.derivation_id.enum || [];
    const keyed = (indexes, spec) => object(Object.fromEntries(indexes.map(index => [String(index), spec])));
    const unitSchema = (unit, requestUnit) => {
      const spec = structuredClone(without(canonical.properties.units.items, ["request_unit"]));
      const languages = description => ({type: "array", minItems: 0, maxItems: 8, uniqueItems: true,
        items: {type: "string", minLength: 2, maxLength: 64}, description});
      spec.properties.requested_prose_languages = languages("BCP47 language tags required by the exact current user request. An explicit output-language instruction overrides the question's language. List each requested language for multilingual prose; [] means unidentified, never a match.");
      spec.properties.actual_prose_languages = languages("BCP47 language tags independently identified in this answer's own prose. Exclude quoted source text, technical names, code and mathematics. List all languages actually used for prose; [] means unidentified, never a match.");
      spec.required.push("requested_prose_languages", "actual_prose_languages");
      spec.anyOf = [
        {properties: {resolution: {enum: ["direct_supported", "grounded_correction"]}, failure_code: {enum: ["none"]}}},
        {properties: {resolution: {enum: ["grounded_shortage", "unfulfilled"]},
          failure_code: {enum: spec.properties.failure_code.enum.filter(code => code !== "none")}}},
      ];
      const defects = spec.properties.defects.items.properties;
      for (const [field, ids] of [
        ["obligation_ids", (unit.obligations || []).map(item => item.id)],
        ["derivation_ids", (unit.derivations || []).map(item => item.id)],
        ["claim_ids", claims.filter(item => item.request_unit === requestUnit).map(item => item.id)],
      ]) {
        const local = new Set(ids.map(id => fields[field].indexOf(id)));
        const indexes = (defects[field].items.enum || []).filter(index => local.has(index));
        defects[field].maxItems = Math.min(defects[field].maxItems, indexes.length);
        defects[field].items = indexes.length ? {type: "integer", enum: indexes} : {type: "integer", minimum: 0};
      }
      return spec;
    };
    const wire = object({
      scope_plan_valid: canonical.properties.scope_plan_valid,
      units: object(Object.fromEntries(scopePlan.map((unit, index) => [String(index), unitSchema(unit, index)]))),
      claims: object(claimSpecs),
      ...(derivationIndexes.length ? {derivations: keyed(derivationIndexes,
        without(canonical.properties.derivations.items, ["derivation_id"]))} : {}),
    });
    const effects = {requested: "request_unfulfilled", required_prerequisite: "answer_materially_incorrect", optional: "none"};
    const exactKeys = (value, required, allowed = required) => value && typeof value === "object" && !Array.isArray(value)
      && required.every(key => Object.hasOwn(value, key)) && Object.keys(value).every(key => allowed.includes(key));
    return {
      parameters: wire,
      languageMatched,
      decode(value) {
        if (!exactKeys(value, wire.required)
          || !exactKeys(value.units, wire.properties.units.required)
          || !exactKeys(value.claims, wire.properties.claims.required)
          || (derivationIndexes.length && !exactKeys(value.derivations, wire.properties.derivations.required))) {
          throw new Error("review_reference_invalid");
        }
        for (const key of ["units", "derivations"]) {
          for (const [index, verdict] of Object.entries(value[key] || {})) {
            const spec = wire.properties[key].properties[index];
            if (!exactKeys(verdict, spec.required, Object.keys(spec.properties))) throw new Error("review_reference_invalid");
          }
        }
        const decoded = {scope_plan_valid: value.scope_plan_valid,
          units: Object.entries(value.units).map(([index, unit]) => {
            const {requested_prose_languages, actual_prose_languages, ...verdict} = unit;
            languageMatched(unit);
            return {...verdict, request_unit: Number(index)};
          }),
          claims: [], mathematical_presentation: [],
          ...(derivationIndexes.length ? {derivations: Object.entries(value.derivations)
            .map(([index, verdict]) => ({...verdict, derivation_id: Number(index)}))} : {}),
        };
        for (const [index, verdict] of Object.entries(value.claims)) {
          if (!exactKeys(verdict, claim.required.filter(key => key !== "presentation"), Object.keys(claim.properties))
            || !Object.hasOwn(effects, verdict.scope_relation)) throw new Error("review_reference_invalid");
          if (!Object.hasOwn(verdict, "presentation")) throw presentationIssue(index, "required");
          if (typeof verdict.presentation !== "string") throw presentationIssue(index, "type");
          if (!Object.hasOwn(presentations, verdict.presentation)) throw presentationIssue(index, "enum");
          if (noMath[Number(index)] && verdict.presentation === "complete") throw presentationIssue(index, "no_typed_math");
          const {scope_relation, presentation, ...support} = verdict;
          decoded.claims.push({...support, claim_id: Number(index), mappings: [{
            request_unit: claims[Number(index)].request_unit, effect_if_removed: effects[scope_relation],
          }]});
          decoded.mathematical_presentation.push({claim_id: Number(index), ...presentations[presentation]});
        }
        return translate(decoded, true);
      },
      encode(value) {
        const encoded = translate(value, false);
        return {scope_plan_valid: encoded.scope_plan_valid,
          // Canonical fixtures lack language observations; native submissions never use this encoder.
          units: Object.fromEntries(encoded.units.map(({request_unit, ...unit}) =>
            [request_unit, {...unit, requested_prose_languages: ["en"], actual_prose_languages: ["en"]}])),
          claims: Object.fromEntries(encoded.claims.map(({claim_id, mappings, ...verdict}) => {
            const effect = mappings.find(item => item.request_unit === claims[claim_id].request_unit)?.effect_if_removed;
            if (!effect || mappings.length !== 1 || effect === "request_content_repeated") throw new Error("review_reference_invalid");
            const {requires_typeset_math, typeset_math_complete} = encoded.mathematical_presentation.find(item => item.claim_id === claim_id);
            const presentation = Object.keys(presentations).find(key => (
              presentations[key].requires_typeset_math === requires_typeset_math
              && presentations[key].typeset_math_complete === typeset_math_complete
            ));
            if (!presentation) throw presentationIssue(claim_id, "type");
            return [claim_id, {...verdict, failure_detail: verdict.failure_detail || "",
              scope_relation: Object.keys(effects).find(key => effects[key] === effect), presentation}];
          })),
          ...(derivationIndexes.length ? {derivations: Object.fromEntries(encoded.derivations
            .map(({derivation_id, ...verdict}) => [derivation_id, verdict]))} : {}),
        };
      },
    };
  }
  return { tables, encode: value => translate(value, false), decode: value => translate(value, true), schema, certificateWire };
}
