const assert = require('node:assert/strict');
const {layoutFor} = require('../assets/app.js');

// The native WebView test measures the actual viewport. These checks exercise
// sizing invariants across its possible heights and both ends of the zoom range.
let combinations = 0;
for (let available = 175; available <= 1100; available += 7) {
  let previous;
  for (const zoom of [70, 85, 100, 115, 130]) {
    const layout = layoutFor(available, zoom, true);
    assert(layout.card * 5 <= available, 'Five whole cards must fit the measured viewport');
    assert(layout.card <= 132, 'Tall screens keep compact rows instead of adding blank space');
    if(available <= 660)assert(available - layout.card * 5 < 5, 'Avoid dropping a row due to rounding');
    const content = layout.pad * 2 + layout.gap * 2 + 1 + layout.actionHeight + layout.titleLine * layout.titleLines + layout.summaryLine * layout.summaryLines;
    assert(content <= layout.card + .01, `Text must fit the card: height=${available}, zoom=${zoom}, content=${content}, card=${layout.card}`);
    assert(layout.titleLines >= 1 && layout.summaryLines >= 1);
    assert(layout.title >= 8 && layout.summary >= 7);
    if (previous) {
      assert(layout.title >= previous.title, `Increasing zoom must not shrink titles: height=${available}, zoom=${zoom}`);
      assert(layout.summary >= previous.summary, `Increasing zoom must not shrink summaries: height=${available}, zoom=${zoom}`);
      assert.equal(layout.card, previous.card, 'Locked card heights must stay constant while zooming');
    }
    previous = layout;
    combinations++;
  }
}
for (const available of [295, 378]) {
  let previous = layoutFor(available,70,true);
  for (let zoom=71; zoom<=130; zoom++) {
    const current = layoutFor(available,zoom,true);
    assert(current.title >= previous.title && current.summary >= previous.summary, 'Actual small-screen WebView sizes must scale monotonically at each percentage');
    previous = current;
  }
}
assert(layoutFor(500,130,false).title > layoutFor(500,70,false).title);
assert(layoutFor(500,130,false).card > layoutFor(500,70,false).card);
assert.equal(layoutFor(800,100,true).summaryLines,2);
assert.equal(layoutFor(250,100,true).titleLines,1);
console.log(`Reading layout: ${combinations} viewport/zoom combinations passed; monotonic scaling, at least five cards, 132px compact cap and flexible reading mode passed.`);
