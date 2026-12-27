// Which step of the progress bar a stage of the pipeline (stages.py) belongs to. `model` corrects the draft, if there is one.
export function stepOf(phase, stage, model) {
  const steps = ['Getting the converter ready', 'Rendering the PDF', 'Reading the notes with homr',
    ...(model ? ['Checking the draft', `Correcting the draft with ${model}`] : []), 'Engraving the score'];
  const writing = /^(Transcribe|Correct|Validate)/.test(stage);  // MusicXML that is not valid goes back to whoever wrote it
  const at = phase === 'Source' ? 1 : phase === 'Draft' ? (writing ? 2 : 3) : phase === 'Correction' ? (writing ? 4 : 5) : 0;
  // homr's draft was not valid, so the model writes it.
  return { at, of: steps.length, text: stage === 'Transcribe with model' ? `Reading the notes with ${model}` : steps[at] };
}
