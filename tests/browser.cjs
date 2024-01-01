const { chromium } = require("playwright");
const { pathToFileURL } = require("node:url");
const path = require("node:path");
const fs = require("node:fs");
const assert = require("node:assert/strict");

async function waitFor(page, selector, expected) {
  await page.locator(selector).getByText(expected, { exact: false }).first().waitFor();
}

async function run() {
  const [input, output, report, review] = process.argv.slice(2);
  if (!input || !output) throw new Error("expected dashboard and screenshot paths");
  const browser = await chromium.launch({
    channel: "chrome", headless: true, args: ["--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1050}});
    const errors = [];
    const outbound = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("request", req => { if (/^https?:/.test(req.url())) outbound.push(req.url()); });
    await page.goto(pathToFileURL(path.resolve(input)).href);
    assert.equal(await page.title(),"Spot Foundry | Research terminal");
    await waitFor(page,"#metrics","Strategy return");
    const canvasPainted = await page.locator("#equity").evaluate(canvas => {
      const ctx = canvas.getContext("2d");
      return ctx.getImageData(0,0,canvas.width,canvas.height).data.some((value,i) => i % 4 === 3 && value > 0);
    });
    assert(canvasPainted,"replay chart has rendered marks and lines");
    await page.screenshot({path:output,fullPage:true});
    const start = await page.locator("#clock").textContent();
    const firstZone = page.getByRole("button",{name:/liquidity drought/i});
    await firstZone.click();
    assert.notEqual(await page.locator("#clock").textContent(),start);
    assert.equal(await firstZone.getAttribute("aria-pressed"),"true");
    const previous = Number(await page.locator("#timeline").inputValue());
    await page.getByRole("slider",{name:"Replay time"}).press("ArrowRight");
    assert.equal(Number(await page.locator("#timeline").inputValue()),previous+1);
    await page.getByRole("button",{name:"Play replay"}).click();
    await page.waitForFunction(start => Number(document.querySelector("#timeline").value) > start,previous+1);
    await page.keyboard.press("Escape");
    await page.getByRole("button",{name:"Play replay"}).waitFor();
    const before = await page.locator("#metrics").textContent();
    await page.getByLabel("Fee profile").selectOption("fees");
    assert.notEqual(await page.locator("#metrics").textContent(),before);
    await page.getByLabel("Execution model").selectOption("conservative");
    await page.getByRole("link",{name:"Execution",exact:true}).click();
    await waitFor(page,"#execution","Paper ledger");
    await page.getByLabel("Event",{exact:true}).selectOption("fill");
    assert((await page.locator("#audit tbody tr").count()) > 1);
    assert((await page.locator("#audit tbody td:nth-child(2)").allTextContents()).every(value => value === "fill"));
    const pageCount = await page.locator("#page-status").textContent();
    await page.getByRole("button",{name:"Next",exact:true}).click();
    assert.notEqual(await page.locator("#page-status").textContent(),pageCount);
    await page.reload();
    await waitFor(page,"#execution","Run provenance");
    await page.getByRole("link",{name:"Research",exact:true}).click();
    await page.locator("#import-report").setInputFiles({name:"broken.json",mimeType:"application/json",buffer:Buffer.from("{")});
    await waitFor(page,"#research","invalid JSON");
    if (report) {
      const source = JSON.parse(fs.readFileSync(report,"utf8"));
      await page.locator("#import-report").setInputFiles(report);
      await waitFor(page,"#research",`${source.completed} comparisons`);
      await page.locator("#historical-profile").selectOption("outage");
      assert.equal(await page.locator("#history tbody tr").count(), source.comparisons.filter(row => row.profile === "outage").length);
    }
    if (review) {
      await page.locator("#import-review").setInputFiles({name:"wrong.json",mimeType:"application/json",buffer:Buffer.from("{}")});
      await waitFor(page,"#review-state","does not match");
      await page.locator("#import-review").setInputFiles(review);
      await waitFor(page,"#review-state","Loaded");
      await page.locator("#review-equity").waitFor({state:"visible"});
      await page.getByLabel("Review cost profile").selectOption("outage");
      await page.getByLabel("Review ledger").selectOption("1");
      await page.getByLabel("Review event").selectOption("mark");
      assert((await page.locator("#review-table tbody td:nth-child(2)").allTextContents())
        .every(value => value === "mark"));
      await page.getByText("Archive and trace hashes",{exact:true}).click();
      await waitFor(page,"#review-hashes","Sleeve trace");
      await page.locator(".review-panel").screenshot({path:output.replace(/\.png$/,"-review.png")});
    }
    await page.setViewportSize({width:390,height:844});
    await page.getByRole("link",{name:"Overview",exact:true}).click();
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    await page.screenshot({path:output.replace(/\.png$/,"-mobile.png"),fullPage:true});
    assert.deepEqual(errors,[]);
    assert.deepEqual(outbound,[]);
    console.log(JSON.stringify({browser:browser.version(),desktop:[1440,1050],mobile:[390,844],
      historyImport:!!report,runReviewImport:!!review,checks:["render","scenario jump","keyboard scrub","play","cancel",
        "cost mode","audit filter and paging","reload","invalid report","responsive bounds","offline"]}));
  } finally { await browser.close(); }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
