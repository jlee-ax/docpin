import {quickReadState} from './quick-state.js';
import quickReader from './quick-reader.js';

const TRANSPORT = 'docpin-quick-result-v1';
const MAX_RESULT_BYTES = 64 * 1024;

export default function quickResult(pi) {
  const context = JSON.parse(process.env.DOCPIN_QUICK_RESULT_CONTEXT || 'null');
  if (context?.transport !== TRANSPORT || !/^[0-9a-f]{32}$/.test(context.run_id || '')) return;
  // Both tools must capture the same ExtensionAPI object for the per-run read registry.
  if (context.document) {
    quickReader(pi);
    pi.on('before_provider_request', event => {
      if (event.payload?.text?.format?.type !== 'json_object') return;
      const text = {...event.payload.text};
      delete text.format;
      return {...event.payload, text};
    });
  }
  let attempted = false;
  let submitted = false;
  let terminal = false;

  // A malformed/mixed final batch must not start a formatting-repair model turn.
  pi.on('turn_end', (event, ctx) => {
    if (event.message?.content?.some(item => item.type === 'toolCall' && item.name === 'docpin_quick_submit')) {
      attempted = true;
      if (!terminal || !submitted) ctx.abort();
    }
  });
  pi.on('message_end', event => {
    if (event.message?.role !== 'assistant') return;
    const calls = event.message.content.filter(item => item.type === 'toolCall');
    terminal = !attempted && calls.length === 1 && calls[0].name === 'docpin_quick_submit';
  });
  pi.registerTool({
    name: 'docpin_quick_submit', label: 'Return Quick result',
    description: 'Finish this Quick request exactly once, after reading. Call this tool alone, never in a batch with a read or another submission. answer is reader-facing Markdown, not an outer JSON envelope. viewer_intent contains only the allowed requested/actions object, or null. This is result transport only: no browser action has executed. Do not claim actions completed. No reviewer, rewrite or additional model call follows submission.',
    parameters: {type: 'object', additionalProperties: false, required: ['answer', 'viewer_intent'], properties: {
      answer: {type: 'string', minLength: 1, maxLength: 32000},
      viewer_intent: {anyOf: [{type: 'null'}, {type: 'object', additionalProperties: false,
        required: ['requested', 'actions'], properties: {
          requested: {type: 'boolean'},
          actions: {type: 'array', maxItems: 4, items: {type: 'object', required: ['type'],
            properties: {type: {type: 'string'}}, additionalProperties: true}},
          coverage: {type: 'array', maxItems: 4, items: {type: 'object', additionalProperties: false,
            required: ['label', 'ranges', 'status'], properties: {
              label: {type: 'string', minLength: 1, maxLength: 120},
              ranges: {type: 'array', maxItems: 16, items: {type: 'object', additionalProperties: true}},
              status: {type: 'string', enum: ['selected', 'unresolved']},
            }}},
        }}]},
    }},
    async execute(toolCallId, params, signal) {
      const valid = !submitted && !signal?.aborted && terminal && typeof params?.answer === 'string'
        && params.answer.trim() && params.answer.length <= 32000
        && Object.keys(params).length === 2 && Object.hasOwn(params, 'viewer_intent')
        && Buffer.byteLength(JSON.stringify(params), 'utf8') <= MAX_RESULT_BYTES;
      submitted = true;
      attempted = true;
      if (!valid) {
        terminal = false;
        return {content: [{type: 'text', text: 'Quick submission was not accepted; no browser action executed.'}],
          details: {transport: TRANSPORT, received: false}, terminate: true};
      }
      const ranges = [...(params.viewer_intent?.actions || []), ...(params.viewer_intent?.coverage || [])]
        .flatMap(item => item.ranges || []);
      const observed = ranges.every(range => !Object.hasOwn(range, 'anchor') || quickReadState(pi).anchors.has(range.anchor));
      return {
        content: [{type: 'text', text: 'Quick result received by host; browser actions remain unexecuted.'}],
        details: {...context, tool_call_id: toolCallId, received: true,
          answer: params.answer, viewer_intent: params.viewer_intent, intent_observed: observed},
        terminate: true,
      };
    },
  });
}
