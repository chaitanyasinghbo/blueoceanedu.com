#!/usr/bin/env python3
"""Generate lp/ and iblp/ from index.html.

The landing pages were always meant to be index.html with a different hero:
same proof, same method story, same outcomes, same team, same advisors, same
admits wall, same right-fit block, same footer. Kept by hand, they drifted --
by the time this script was written index.html had a framed hero picture, a
scrolling press strip and a retuned wash that neither landing page had, and
lp/main.css was 2,200 lines behind main.css.

So the rule is enforced rather than remembered:

    index.html            the source of everything below the hero
    tools/landing-hero.html   the one part that differs, in three marked parts
    this script           applies the per-page transforms and writes the pages

Outputs, all generated, none hand-edited:

    lp/lp.html      lp/index.html      lp/main.css      lp/next-steps.html
    iblp/iblp.html  iblp/index.html    iblp/main.css    iblp/next-steps.html

Run it after any change to index.html, next-steps.html, main.css or the
hero partial:

    python3 tools/build-landing-pages.py

Why each folder gets its own main.css and its own copy of the logo folders:
the landing pages are served as self-contained directories, so nothing in them
may reach up to the repo root. That is why the script copies rather than links.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ── Per-page configuration ───────────────────────────────────────────
# lp and iblp differ in three strings and nothing else. Keeping that
# literally true is the point: a fourth difference belongs in this dict,
# not in one of the generated files.
PAGES = [
    {
        "dir": "lp",
        "named_file": "lp.html",
        "title": "Admissions | Blue Ocean Education",
        "pageview_event": "EVALUATION_PAGEVIEW",
        "thankyou_event": "EVALUATION_THANKYOUPAGE",
        "form_source": "lp_landing_page",
        "h1": "Building the most <span>unique</span> Indian profiles "
              "for college admissions",
    },
    {
        "dir": "iblp",
        "named_file": "iblp.html",
        "title": "IBDP Admissions | Blue Ocean Education",
        "pageview_event": "IB_EVALUATION_PAGEVIEW",
        "thankyou_event": "IB_EVALUATION_THANKYOUPAGE",
        "form_source": "iblp_landing_page",
        "h1": "Building the most <span>unique</span> Indian IBDP&reg; profiles "
              "for college admissions",
    },
]

DESCRIPTION = ("Blue Ocean helps ambitious Indian students develop the depth, "
               "originality, and discipline required to compete for the "
               "world's most selective universities.")

# Analytics lives in index.html now, inside the @analytics sentinels, so the
# main site and both landing pages carry one identical block. The only line
# that differs is the dataLayer pageview event, swapped below. Injecting a
# second block here instead would give the landing pages two pixels and count
# every visit twice.
PAGEVIEW_MARKER = 'dataLayer.push({ "event": "SITE_PAGEVIEW" });'

# The @analytics sentinels. The block between them is asserted identical on
# every root page below, which is the check that was missing when PostHog was
# added: the key and its options live in posthog-init.js, but the two lines
# that load it are in eleven heads and have to stay the same eleven lines.
ANALYTICS_OPEN = "<!-- @analytics"
ANALYTICS_CLOSE = "<!-- /@analytics -->"

# lp-v2 is hand-maintained and deliberately outside this build, for the reasons
# in lp-v2/README.md. It is still served self-contained, so it carries its own
# copies of the two files that hold the conversion and the analytics config. A
# copy quietly falling behind is precisely the drift this script exists to
# stop, so both are checked even though neither is generated.
LPV2_SHARED = ["lead-events.js", "posthog-init.js"]
THANKYOU_MARKER = 'dataLayer.push({ "event": "SITE_THANKYOUPAGE" });'

# The search block, written into every root page by tools/build-seo.py between
# these two sentinels. A landing page inherits index.html's head wholesale, so
# without a swap here all four generated pages would ship the home page's
# canonical, the home page's `og:url`, and a second and third full copy of the
# organisation and founder schema.
#
# What they get instead is `noindex, follow` and no schema at all, for two
# reasons that are worth writing down because the instinct is to leave them
# indexable and hope for extra coverage.
#
# **Below the hero these pages ARE index.html.** Same proof, same method, same
# outcomes, same team, same admits wall. Indexed, they are two near-duplicates
# of the one page the site most needs to rank, served on their own hostnames,
# which is the textbook way to split a domain's authority three ways.
#
# **`noindex` and a canonical are not the same instruction and do not stack.**
# A canonical says "index the other one instead"; `noindex` says "index
# neither". Sending both lets a crawler pick, so only one ships, and for an ad
# landing page whose whole job is to receive paid traffic it is `noindex`.
# `follow` stays, so the links out to the real pages still pass.
SEO_OPEN = "<!-- @seo -->"
SEO_CLOSE = "<!-- /@seo -->"

# Site pages a landing page links out to. A landing page is often served on its
# own hostname, so every one of these has to be absolute or it 404s.
SITE_PAGES = ["method.html", "founder.html", "results.html", "fit.html",
              "team.html", "privacy.html", "refund-policy.html",
              "index.html"]

# Directories that exist only at the repo root and are not copied down. The
# case-study pages are linked from the student-stories section, which ships
# archived and hidden; the links are still rewritten, because a section that
# gets un-archived should not take four dead links with it.
SITE_PATH_PREFIXES = ["case-studies/"]

SITE_ORIGIN = "https://blueoceanedu.com/"

# Folders each landing directory needs its own copy of, because it is
# self-contained. Source is the repo root.
ASSET_DIRS = ["alumni-logos", "press-logos", "uni-logos", "admits-blue",
              "blue-profile-arch", "counsel-logos", "counsel-portraits",
              # `fonts` and `brand` are here because each landing folder is
              # also deployed as the ROOT of its own Cloudflare Pages project
              # (lp.blueoceanedu.com, iblp.blueoceanedu.com). The pages link
              # `../ocean-ember.css` and `../brand/favicon.svg`, and `..`
              # CLAMPS at the root rather than escaping it, so from a project
              # root both resolve to `/ocean-ember.css` and `/brand/...`.
              #
              # Without these copies that is a 404, and Pages answers a 404
              # with index.html at status 200. The browser gets `text/html`
              # where it asked for a stylesheet, refuses it, and the whole
              # Ocean Ember layer silently does not apply: both subdomains
              # served the old placeholder logo, Bricolage Grotesque and the
              # pre-rebrand palette for as long as they have been up.
              #
              # `ocean-ember.css` resolves its own url() against itself, so
              # `fonts/` and `brand/` have to sit beside it, which is what
              # these two entries are for.
              "fonts", "brand"]

# Single files, same reason. `founder/sanjay.webp` is the only file used out of
# a 944KB folder, so it is named rather than copied wholesale.
#
# Both sizes of the hero photograph ship. The landing hero has no framed
# picture, but it carries the same wash, and the wash swaps to the 1200px copy
# under 900px. `hero-student.webp` is deliberately absent: the cutout lives in
# index.html's framed hero, which is the one part of the page these folders
# replace.
#
# `ocean-ember.css` ships for the same reason `fonts` and `brand` do: served as
# its own Pages root, a landing folder has no parent to climb to. Served from
# blueoceanedu.com/lp/ the climb still reaches the repo root copy, so this one
# is only ever read on the subdomains. It is a copy, not a link, which means
# **a change to ocean-ember.css needs a rebuild to reach lp/ and iblp/**, the
# same rule main.css already lives by.
ASSET_FILES = ["school-fees.js", "lead-events.js", "posthog-init.js",
               "hero-campus.webp", "hero-campus-1200.webp", "hero-campus-900.webp",
               "institution-harvard.webp", "institution-oxford.webp",
               "founder/sanjay.webp", "harvard-hall.webp",
               "ocean-ember.css"]


def fail(msg):
    sys.exit("build-landing-pages: " + msg)


def esc(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))


def swap_seo(html, title, description, where):
    """Replace the generated search block with the landing-page one.

    Open Graph survives the swap because these URLs are pasted into WhatsApp
    and Instagram all day and a link with no card is a link nobody taps. The
    canonical and the JSON-LD do not, for the reasons above SEO_OPEN.
    """
    start = html.find(SEO_OPEN)
    end = html.find(SEO_CLOSE)
    if start == -1 or end == -1 or end < start:
        fail("%s has no @seo block to swap. Run `python3 tools/build-seo.py` "
             "first: the landing pages inherit their head from index.html and "
             "cannot ship the site's canonical." % where)

    block = "\n".join([
        SEO_OPEN,
        "  <!-- Written by tools/build-landing-pages.py, replacing the block",
        "       tools/build-seo.py puts in index.html. Generated twice over:",
        "       do not hand-edit either copy. -->",
        "  <title>%s</title>" % esc(title),
        '  <meta name="description" content="%s">' % esc(description),
        '  <meta name="robots" content="noindex, follow">',
        "",
        '  <meta property="og:type" content="website">',
        '  <meta property="og:site_name" content="Blue Ocean Education">',
        '  <meta property="og:locale" content="en_IN">',
        '  <meta property="og:title" content="%s">' % esc(title),
        '  <meta property="og:description" content="%s">' % esc(description),
        '  <meta property="og:image" content="%sog-card.jpg">' % SITE_ORIGIN,
        '  <meta property="og:image:width" content="1200">',
        '  <meta property="og:image:height" content="630">',
        '  <meta name="twitter:card" content="summary_large_image">',
        '  <meta name="twitter:title" content="%s">' % esc(title),
        '  <meta name="twitter:description" content="%s">' % esc(description),
        '  <meta name="twitter:image" content="%sog-card.jpg">' % SITE_ORIGIN,
        "  " + SEO_CLOSE,
    ])
    return html[:start] + block + html[end + len(SEO_CLOSE):]


def read_partial(path):
    """Split tools/landing-hero.html on its three markers."""
    text = path.read_text()
    parts = {}
    for name in ("style", "markup", "script"):
        marker = "<!-- @%s -->" % name
        start = text.find(marker)
        if start == -1:
            fail("%s has no %s marker" % (path.name, marker))
        start += len(marker)
        ends = [text.find("<!-- @%s -->" % other)
                for other in ("style", "markup", "script")]
        ends = [e for e in ends if e > start]
        parts[name] = text[start:min(ends) if ends else len(text)].strip("\n")
    return parts


def check_no_heading_backgrounds(where):
    """Fail if a heading selector in ocean-ember.css declares a background.

    Nothing on this site paints a background onto a heading, so a rule that
    does is always an accident. The specific accident this catches: an inlined
    `data:` placeholder meant for one card was spliced into the middle of the
    type-scale selector list, right after `.team-header h2,`. That orphaned
    `h1, h2, h3, .section-title, .numbers-proof-title, .cta-grid h2,
    .fit-block h3, .team-header h2` onto the card's rule, so every heading on
    every page rendered with a blurred photograph behind the words.

    It is exactly the failure a brace check cannot see: the braces balanced,
    the file parsed, and the damage was that a valid rule matched the wrong
    selectors. Cheap to assert, so it is asserted.
    """
    css = (ROOT / "ocean-ember.css").read_text()
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", body):
        selectors, decls = m.group(1), m.group(2)
        if not re.search(r"(^|[\s;])background(-image)?\s*:", decls):
            continue
        for sel in selectors.split(","):
            sel = " ".join(sel.split())
            if re.search(r"(^|[\s>+~.])h[1-3]$|(^|[\s>+~])h[1-3]([\s>+~]|$)", sel) \
               or re.search(r"\b(section-title|numbers-proof-title|page-head h1)\b", sel):
                fail("%s: heading selector `%s` declares a background. A rule "
                     "was almost certainly spliced into a selector list."
                     % (where, sel))


def check_fader_reduced_motion():
    """Fail if the institution card has no picture under reduced motion.

    The blanket `prefers-reduced-motion` block forces `animation-duration:
    1ms` and `animation-iteration-count: 1` on everything. A cross-fade ends
    on `opacity: 0` by design, so under that rule all three frames of the
    institution fader finished invisible a millisecond after the card was
    revealed, leaving only the blurred 32px placeholder behind them. The card
    read as a slideshow frozen on its first slide, on every page it appears
    on, for every visitor with the accessibility setting on.

    Nothing in the CSS is invalid, and the animation genuinely runs, so this
    is another failure no brace or syntax check can see. The fix is a
    reduced-motion rule that drops the animation and shows frame 1 outright;
    this asserts that rule is still there.
    """
    css = re.sub(r"/\*.*?\*/", "", (ROOT / "main.css").read_text(), flags=re.S)
    for m in re.finditer(r"@media[^{]*prefers-reduced-motion[^{]*\{", css):
        depth, i = 1, m.end()
        while depth and i < len(css):
            depth += (css[i] == "{") - (css[i] == "}")
            i += 1
        block = css[m.end():i - 1]
        if not re.search(r"\.institution-fader\s+img\s*\{[^}]*animation\s*:\s*none",
                         block):
            continue
        if re.search(r"\.institution-fader\s+img:first-child\s*\{[^}]*opacity\s*:\s*1",
                     block):
            return
    fail("main.css: no reduced-motion rule leaves the institution fader with a "
         "visible frame. Without one the blanket reduced-motion block ends the "
         "cross-fade on opacity 0 and the card shows nothing but its "
         "placeholder.")


def check_css_balance(css, where):
    """Fail on an unbalanced brace instead of shipping a swallowed stylesheet.

    An unclosed rule does not error in a browser. It silently eats every rule
    after it, which is how a missing `}` on a `@media (max-width: 640px)` block
    took out the whole tail of the landing hero's style and left a submit
    button rendering as an unstyled browser default.
    """
    stripped = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    stripped = re.sub(r'"[^"]*"', '""', stripped)
    stripped = re.sub(r"'[^']*'", "''", stripped)
    depth = stripped.count("{") - stripped.count("}")
    if depth:
        fail("%s has %d unclosed %s; every rule after it is dead"
             % (where, abs(depth), "brace" if abs(depth) == 1 else "braces"))


def analytics_block(html, where):
    start = html.find(ANALYTICS_OPEN)
    end = html.find(ANALYTICS_CLOSE)
    if start == -1 or end == -1 or end < start:
        fail("%s has no @analytics block" % where)
    return html[start:end + len(ANALYTICS_CLOSE)]


def check_analytics_identical():
    """Fail if the @analytics block differs between two root pages.

    The block is byte-identical everywhere except one line, the dataLayer
    pageview event, which build_page and build_next_steps swap. That rule was
    written down and enforced by nothing, which is survivable while the block
    holds two hardcoded ids and stops being survivable the moment it holds a
    third thing that can be half-installed.

    So this reads every root page, blanks the one line that is allowed to
    differ, and asserts one distinct block remains. It also asserts PostHog is
    in it, because a page that quietly lacks the stub does not error: it
    collects nothing, and looks exactly like a page nobody visited.
    """
    blocks = {}
    for path in sorted(ROOT.glob("*.html")):
        block = analytics_block(path.read_text(), path.name)
        if "posthog-init.js" not in block or "window.BOPostHog" not in block:
            fail("%s: the @analytics block does not load PostHog. Every page "
                 "carries the same stub and the same deferred tag; a page "
                 "without them collects nothing and reads as untrafficked."
                 % path.name)
        key = re.sub(r'"event": "[A-Z_]+"', '"event": "SWAPPED"', block)
        blocks.setdefault(key, []).append(path.name)

    if len(blocks) > 1:
        groups = " | ".join(", ".join(names) for names in blocks.values())
        fail("the @analytics block is not identical across the root pages, so "
             "they are no longer measuring the same thing. Groups that agree "
             "with each other: " + groups)


def check_lp_v2_shared():
    """Fail if lp-v2's copy of a shared script has fallen behind the root."""
    target = ROOT / "lp-v2"
    if not target.is_dir():
        return
    for name in LPV2_SHARED:
        dst = target / name
        if not dst.is_file():
            fail("lp-v2/%s is missing. lp-v2 is served self-contained and is "
                 "outside this build, so the copy is manual: cp %s lp-v2/"
                 % (name, name))
        if (ROOT / name).read_bytes() != dst.read_bytes():
            fail("lp-v2/%s has drifted from the root copy, so the landing page "
                 "and the site are counting differently. Copy it across: "
                 "cp %s lp-v2/" % (name, name))


def check_scripts_present(html, where):
    """Every page that calls BOEvents must actually load lead-events.js.

    This is the check for the failure it did not catch the first time: the tag
    went missing from start.html, BOEvents was undefined, and Request
    Consultation threw on the line before the scheduler is revealed, so the
    button did nothing at all. The call sites are wrapped now so a repeat
    would only lose the event, but a page that silently stops counting leads
    is still worth failing the build over.
    """
    calls = "BOEvents." in re.sub(r"/\*.*?\*/", "", html, flags=re.S)
    loads = '<script src="lead-events.js"></script>' in html
    if calls and not loads:
        fail("%s calls BOEvents but never loads lead-events.js" % where)

    # Same failure, one layer along. lead-events.js hands every event to
    # BOPostHog, and the deferred tag is what turns that queue into anything.
    if 'window.BOPostHog' in html \
       and '<script defer src="posthog-init.js"></script>' not in html:
        fail("%s defines the BOPostHog stub but never loads posthog-init.js, "
             "so every event it queues is dropped" % where)


def localise(html):
    """Transforms every generated page in a landing folder needs.

    One level down from the root, and often on its own hostname, so the two
    files a landing folder shares rather than copies have to climb, and every
    link back to the site has to be absolute.
    """
    html = html.replace('href="brand/favicon.svg"', 'href="../brand/favicon.svg"')
    html = html.replace('href="ocean-ember.css"', 'href="../ocean-ember.css"')
    # The font preloads climb for the same reason ocean-ember.css does. `fonts/`
    # is not in ASSET_DIRS: url() inside ocean-ember.css resolves against the
    # stylesheet, which is at the root, so both folders already share one copy
    # of the faces. A preload left relative would fetch /lp/fonts/ and 404,
    # which costs the preload silently rather than loudly, since the real load
    # still comes from the stylesheet.
    html = html.replace('href="fonts/', 'href="../fonts/')
    html = html.replace('href="start.html"', 'href="#formCard"')
    for page in SITE_PAGES:
        html = html.replace('href="%s"' % page, 'href="%s%s"' % (SITE_ORIGIN, page))
    for prefix in SITE_PATH_PREFIXES:
        html = html.replace('href="%s' % prefix, 'href="%s%s' % (SITE_ORIGIN, prefix))
    html = html.replace('href="#top"', 'href="%s"' % SITE_ORIGIN)

    check_scripts_present(html, "generated landing page")

    leftover = sorted(set(re.findall(
        r'href="(?!https?:|#|tel:|mailto:)([^"]+\.html[^"]*)"', html)))
    if leftover:
        fail("these links would 404 from a landing directory, add them to "
             "SITE_PAGES or SITE_PATH_PREFIXES: " + ", ".join(leftover))
    return html


def build_next_steps(source_html, cfg):
    """The submitted page, per landing folder.

    Identical to the root one but for the thank-you event name and the title.
    It is generated rather than kept by hand for the same reason the landing
    pages are: it carries the conversion, and three hand-maintained copies of
    a conversion is three chances for one of them to stop firing quietly.
    """
    html = source_html
    if THANKYOU_MARKER not in html:
        fail("next-steps.html has no @analytics thank-you marker to swap")
    html = html.replace(THANKYOU_MARKER,
                        THANKYOU_MARKER.replace("SITE_THANKYOUPAGE",
                                                cfg["thankyou_event"]), 1)
    html = swap_seo(
        html,
        "Next Steps | %s" % cfg["title"],
        "Your diagnostic call is booked. Here are the most useful next steps "
        "while a Blue Ocean advisor reviews the profile.",
        "%s/next-steps.html source" % cfg["dir"])
    return localise(html)


def build_page(index_html, partial, cfg):
    html = index_html

    # ── head ─────────────────────────────────────────────────────────
    if PAGEVIEW_MARKER not in html:
        fail("index.html has no @analytics pageview marker to swap; the "
             "landing pages would ship with the site's own event name")
    html = html.replace(PAGEVIEW_MARKER,
                        PAGEVIEW_MARKER.replace("SITE_PAGEVIEW",
                                                cfg["pageview_event"]), 1)
    html = swap_seo(html, cfg["title"], DESCRIPTION, "index.html source")

    # ── hero ─────────────────────────────────────────────────────────
    # The partial's style goes at the end of index.html's own inline style, so
    # it wins on anything they both set. The markup replaces the hero-grid and
    # leaves the trust strip below it alone, which is how the press strip stays
    # in sync without being duplicated here.
    check_css_balance(partial["style"], "tools/landing-hero.html @style")
    check_no_heading_backgrounds("ocean-ember.css")
    check_fader_reduced_motion()

    style_end = html.rfind("</style>")
    if style_end == -1:
        fail("index.html has no inline <style> to append the hero style to")
    html = (html[:style_end] + "\n" + partial["style"] + "\n  "
            + html[style_end:])

    grid_start = html.find('      <div class="hero-grid">')
    trust_start = html.find('      <div class="trust-band">')
    if grid_start == -1 or trust_start == -1 or trust_start < grid_start:
        fail("could not find the hero-grid / trust-band pair in index.html")
    html = (html[:grid_start]
            + partial["markup"].replace("{{H1}}", cfg["h1"])
            + "\n\n" + html[trust_start:])

    # ── scripts ──────────────────────────────────────────────────────
    body_end = html.rfind("</body>")
    script = partial["script"].replace("{{FORM_SOURCE}}", cfg["form_source"])
    html = (html[:body_end]
            + '  <script src="school-fees.js"></script>\n'
            + '  <script src="lead-events.js"></script>\n'
            + "  <script>\n" + script + "\n  </script>\n\n"
            + html[body_end:])

    # ── links ────────────────────────────────────────────────────────
    # Done after the hero is grafted in, so the hero's own markup is covered
    # by the same pass.
    html = localise(html)



    # The nav's links, actions and mobile panel are hidden by the hero
    # partial's CSS rather than stripped from the markup, so the header keeps
    # one shape across all four pages and a change to index.html's nav cannot
    # break the build. The panel is inert with nothing able to open it.
    return html


def sync_assets(target, report):
    for name in ASSET_DIRS:
        src = ROOT / name
        if not src.is_dir():
            report.append("  missing source dir, skipped: %s" % name)
            continue
        dst = target / name
        dst.mkdir(parents=True, exist_ok=True)
        for f in sorted(src.iterdir()):
            if f.is_file() and not f.name.startswith("."):
                if f.suffix.lower() in (".py", ".md", ".txt"):
                    continue
                shutil.copy2(f, dst / f.name)
    for name in ASSET_FILES:
        src = ROOT / name
        if not src.is_file():
            report.append("  missing source file, skipped: %s" % name)
            continue
        dst = target / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def audit_assets(html, target, report):
    """Warn, do not fail, on references the landing folder cannot serve.

    A warning rather than an error because index.html itself ships four dead
    references inside the archived student-stories section. The landing pages
    inherit exactly what index.html has, and a build that refuses to run until
    an unrelated archived section is cleaned up is a build nobody runs.
    """
    refs = set(re.findall(
        r'(?:src|data-blue|data-green)="([^"]+\.(?:png|jpg|jpeg|svg|webp|js))"', html))
    missing = sorted(r for r in refs
                     if not r.startswith(("http", "//", "data:"))
                     and not (target / r).exists())
    for m in missing:
        report.append("  ! %s/%s is referenced but not present "
                      "(index.html has the same gap)" % (target.name, m))


def run_sibling(script, args, must_pass):
    """Run another builder in this folder and report what it said.

    The landing pages inherit index.html's head, so a stale @seo block would
    be copied into four generated files before anyone noticed. Checking it
    here means the one command everybody already runs is the one that catches
    it. The sitemap is rebuilt rather than checked, because it is generated
    from git and there is never a reason not to have it current.
    """
    result = subprocess.run([sys.executable, str(ROOT / "tools" / script)] + args,
                            capture_output=True, text=True)
    output = (result.stdout + result.stderr).strip()
    if result.returncode and must_pass:
        fail("%s\n  (from tools/%s)" % (output, script))
    return output


def main():
    index_path = ROOT / "index.html"
    next_steps_path = ROOT / "next-steps.html"
    partial_path = ROOT / "tools" / "landing-hero.html"
    for p in (index_path, next_steps_path, partial_path, ROOT / "main.css"):
        if not p.is_file():
            fail("cannot find %s" % p)

    run_sibling("build-seo.py", ["--check"], must_pass=True)
    run_sibling("build-faq.py", ["--check"], must_pass=True)
    check_analytics_identical()
    check_lp_v2_shared()

    index_html = index_path.read_text()
    next_steps_html = next_steps_path.read_text()
    partial = read_partial(partial_path)
    report = []

    for cfg in PAGES:
        target = ROOT / cfg["dir"]
        target.mkdir(exist_ok=True)

        html = build_page(index_html, partial, cfg)

        # The named file and index.html in each folder are byte-identical. The
        # named one is what gets linked in campaigns; index.html is what makes
        # the bare directory URL serve the same page.
        (target / cfg["named_file"]).write_text(html)
        (target / "index.html").write_text(html)
        (target / "next-steps.html").write_text(
            build_next_steps(next_steps_html, cfg))
        shutil.copy2(ROOT / "main.css", target / "main.css")
        sync_assets(target, report)

        report.append("  %s/%s and %s/index.html  (%d lines)"
                      % (cfg["dir"], cfg["named_file"], cfg["dir"],
                         html.count("\n") + 1))
        report.append("  %s/next-steps.html" % cfg["dir"])
        audit_assets(html, target, report)

    print("build-landing-pages: wrote")
    for line in report:
        print(line)
    print(run_sibling("build-sitemap.py", [], must_pass=True))


if __name__ == "__main__":
    main()
