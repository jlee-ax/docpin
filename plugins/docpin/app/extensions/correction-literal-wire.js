import assert from "node:assert/strict";
import {unsafeString} from "./docpin-client.js";

const ENCODE = new Map([["&", "&amp;"], ["\\", "&#92;"], ["\t", "&#9;"], ["\n", "&#10;"], ["\r", "&#13;"]]);
const DECODE = new Map([...ENCODE].map(([character, token]) => [token, character]));
const TOKEN = /&(?:amp|#92|#9|#10|#13);/g;
export const LITERAL_PATTERN = "^(?:[^&\\\\\\u0000-\\u001f\\u007f]|&amp;|&#92;|&#9;|&#10;|&#13;)+$";
const RAW_WIRE_CHARACTERS = /[\\\x00-\x1f\x7f]/;
const literalShape = new RegExp(LITERAL_PATTERN, "u");
const exact = (value, keys) => value && typeof value === "object" && !Array.isArray(value)
  && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
const requireLiteral = value => assert.ok(typeof value === "string" && !unsafeString(value),
  "correction_literal_text_invalid");

export function encodeCorrectionLiteral(value) {
  requireLiteral(value);
  return value.replace(/[&\\\t\n\r]/g, character => ENCODE.get(character));
}

export function decodeCorrectionLiteral(value) {
  assert.ok(typeof value === "string" && value.length > 0 && !RAW_WIRE_CHARACTERS.test(value)
    && literalShape.test(value), "correction_literal_wire_invalid");
  // A single pass preserves literal entity text; never recursively decode the result.
  const decoded = value.replace(TOKEN, token => DECODE.get(token));
  requireLiteral(decoded);
  assert.equal(encodeCorrectionLiteral(decoded), value, "correction_literal_wire_invalid");
  return decoded;
}

export function encodeCorrectionPrompt(prompt) {
  assert.ok(prompt && typeof prompt === "object" && !Array.isArray(prompt), "correction_literal_prompt_invalid");
  const encoded = structuredClone(prompt);
  // Other text, including source records and fallible review feedback, is not wire-encoded.
  for (const key of ["segments", "editable_targets"]) {
    if (!Object.hasOwn(encoded, key)) continue;
    assert.ok(Array.isArray(encoded[key]), "correction_literal_prompt_invalid");
    for (const row of encoded[key]) {
      assert.ok(row && typeof row === "object" && !Array.isArray(row) && typeof row.text === "string",
        "correction_literal_prompt_invalid");
      row.text = encodeCorrectionLiteral(row.text);
    }
  }
  return encoded;
}

export function correctionLiteralWire(parameters) {
  const canonical = structuredClone(parameters);
  const patches = canonical?.properties?.patches, row = patches?.items;
  const replacement = row?.properties?.replacement;
  const keys = Object.keys(row?.properties || {});
  const idKey = keys.find(key => key === "segment_id" || key === "target_id");
  const id = row?.properties?.[idKey];
  assert.ok(canonical?.type === "object" && canonical.additionalProperties === false
    && exact(canonical.properties, ["patches"]) && JSON.stringify(canonical.required) === '["patches"]'
    && patches.type === "array" && Number.isInteger(patches.minItems) && patches.minItems > 0
    && Number.isInteger(patches.maxItems) && patches.maxItems >= patches.minItems
    && row.type === "object" && row.additionalProperties === false && keys.length === 2 && idKey
    && row.required?.length === 2 && row.required.includes(idKey) && row.required.includes("replacement")
    && ["integer", "string"].includes(id.type) && Array.isArray(id.enum) && id.enum.length
    && replacement.type === "string" && Number.isInteger(replacement.minLength) && replacement.minLength > 0
    && Number.isInteger(replacement.maxLength) && replacement.maxLength >= replacement.minLength
    && Object.keys(replacement).every(key => ["type", "minLength", "maxLength", "description"].includes(key)),
  "correction_literal_schema_unsupported");
  const wire = structuredClone(canonical);
  wire.properties.patches.items.properties.replacement = {
    ...replacement,
    maxLength: replacement.maxLength * 5,
    pattern: LITERAL_PATTERN,
    description: "Literal-transport replacement: &amp; is ampersand, &#92; is one backslash, "
      + "&#9;/&#10;/&#13; are tab/LF/CR. No raw backslash or control characters. "
      + `Decoded canonical length remains ${replacement.minLength}..${replacement.maxLength}.`,
  };
  function transform(value, decoding) {
    assert.ok(exact(value, ["patches"]) && Array.isArray(value.patches)
      && value.patches.length >= patches.minItems && value.patches.length <= patches.maxItems,
    "correction_literal_patch_invalid");
    const seen = new Set();
    return {patches: value.patches.map(item => {
      assert.ok(exact(item, [idKey, "replacement"]) && id.enum.includes(item[idKey])
        && !seen.has(item[idKey]), "correction_literal_patch_invalid");
      seen.add(item[idKey]);
      let text = item.replacement;
      assert.ok(typeof text === "string" && text.length <= replacement.maxLength * (decoding ? 5 : 1),
        "correction_literal_length_invalid");
      if (decoding) text = decodeCorrectionLiteral(text);
      else requireLiteral(text);
      assert.ok(text.length >= replacement.minLength && text.length <= replacement.maxLength,
        "correction_literal_length_invalid");
      return {[idKey]: item[idKey], replacement: decoding ? text : encodeCorrectionLiteral(text)};
    })};
  }
  return {
    parameters: wire,
    encode: value => transform(value, false),
    decode: value => transform(value, true),
    encodePrompt: encodeCorrectionPrompt,
    instruction: "Literal transport applies ONLY to patches[*].replacement, segments[*].text and editable_targets[*].text. "
      + "In those fields &amp; denotes one literal ampersand, &#92; one backslash, and &#9;/&#10;/&#13; tab/LF/CR. "
      + "To quote literal entity text, encode its ampersand once: &amp;#92; means the literal text &#92;, not a backslash. "
      + "Every other prompt field, including original sources, audit and prior_review_findings, uses ordinary JSON text, "
      + "not this codec. Encode characters when copying that text into replacement. Offsets and IDs refer to the canonical "
      + "original draft, not encoded text positions. The host decodes once without guessing intent or fixing doubled tokens. "
      + "Preserve deliberate TeX rowbreaks and code/verbatim. This transport adds no source or review authority.",
  };
}
