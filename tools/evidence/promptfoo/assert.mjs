// Single local configuration for both cohorts. Inputs are canonical JSON strings,
// never template code, references to files, provider prompts or executable assertions.
import { assertions } from 'promptfoo';
import { readFileSync } from 'node:fs';

const results = [];
for (const [output, value] of JSON.parse(readFileSync(0, 'utf8'))) {
  const result = await assertions.runAssertion({
    assertion: { type: 'equals', value },
    test: {},
    providerResponse: { output },
  });
  results.push(result.pass);
}
process.stdout.write(JSON.stringify(results));
