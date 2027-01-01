"use strict";

// Shortcuts say ⌘ on a Mac. app.js uses this too, and loads after this file.
const MAC = /Mac|iPhone|iPad/.test(navigator.userAgentData?.platform || navigator.platform || "");
const MOD = MAC ? "⌘" : "Ctrl";

// [[Label]] names something on screen. A test checks that each one really exists.
const HELP_GROUPS = [
  {
    title: "Getting started",
    sections: [
      {
        id: "start", title: "Opening the program",
        what: "Everything runs on your own computer, inside a browser window. A Claude Code session has to stay open, because that's what keeps the program running. Each person needs their own Claude Code and uses their own Claude usage.",
        example: "In a terminal, run <code>claude</code>, then type <code>/worksheet</code>. A browser window opens at your dashboard.",
        how: [
          "The address <code>/worksheet</code> prints carries a private key once. The page keeps it for that tab and takes it out of the address bar, so a bookmark or a new tab needs <code>/worksheet</code> again.",
          "The page only works while a Claude session is open and <code>/worksheet</code> has been run in it.",
          "Your work is saved as you go, so closing the window or the session loses nothing.",
        ],
      },
      {
        id: "dashboard", title: "The dashboard",
        what: "Your home page: one list of every worksheet, quiz, study guide, equation sheet and course, with search, filters and sorting, and what Claude is making right now.",
        example: "To find your Kreyszig section 2.10 work, set Topic to MAE 692 and Section to 2.10, or just type 2.10 in the search box.",
        how: [
          "Search looks through titles, topics, areas, kinds, textbooks and sections, and lists library files whose names match, with a link to search inside them.",
          "Filter by Area, Topic, Type and Section. An area is a broad shelf, like Science or Languages, holding topics such as MAE 692 or Spanish, so choosing an area narrows the Topic menu. Section appears once a topic is chosen, and a set that lists several sections shows under each one.",
          "Sort by recently used, newest, name or least finished. The list shows 20 at a time, with [[Show more]] for the rest.",
          "Your search, filters and sort are remembered. [[Clear search and filters]] shows everything again.",
          "To delete worksheets, quizzes and documents, press [[Select]], tick them (or [[Select all shown]] after filtering), then [[Delete]]. Their progress and saved questions go too, and it can't be undone. A course, and anything it made, is deleted from the course's own page; once the course is gone, the items it left in your list can be deleted here.",
          "A row saying Claude is making this turns into the finished item by itself, so there's no need to refresh.",
          "[[New]] at the top makes a worksheet or quiz, study guide, equation sheet or course. Courses are listed here with everything else.",
          "The tabs at the top left switch between [[Dashboard]], [[Library]], [[Statistics]] and [[Help]] from any page. Inside a worksheet, [[Dashboard]] takes you back.",
          "The sun and moon button at the top right switches between light and dark colors on any page.",
          "[[Update]] checks for a newer version and installs it. Restart Claude Code and run /worksheet afterward to see what's new.",
        ],
      },
      {
        id: "statistics", title: "Statistics",
        what: "How each thing you're studying is going. It opens on every class, then a class opens on its topics, and a topic on the kinds of problem inside it, the steps you slip on and the questions you missed.",
        example: "Open [[Statistics]], click MAE 692, then Undetermined coefficients, to see which rule goes wrong and what you wrote.",
        how: [
          "An answer counts as right when you got it on the first try without seeing the answer. A nudge or method hint is fine. Skipped and pre-filled steps don't count.",
          "Under 60% needs work and 75% or more is strong, once there are 5 answers. Before that it says there isn't enough yet.",
          "Worksheets, quizzes, courses and exams count together. Use the Show menu to see one kind.",
          "[[Practice weak spots]] on a class and [[Practice this]] on a topic ask Claude for new questions aimed at what you missed. A Practice button on one kind of problem, or one step, keeps to just that. You choose how many before anything is sent, and it shows up on the dashboard.",
          "Due for review brings a topic back 3 days after you studied it, then after 7, 16, 35 and 90 days while it goes well. Getting under 60% right starts it over, and studying early doesn't skip ahead. A day needs 3 answers to count. The dashboard says when something is due.",
          "[[Review a mix]] asks Claude for a short set over up to three due topics. [[Stop reviews here]] ends them for a class or topic you're done with, and [[Turn reviews on]] brings them back.",
          "Exam readiness: on a class, press [[Add an exam]], give it a name, a date if you have one, and its topics. A topic is ready when 75% or more of your latest 20 answers on it were right on the first try and it isn't due for review. It doesn't predict a grade.",
          "[[Practice what's not ready]] covers up to three of an exam's weakest topics, including ones you haven't tried. [[Make a practice exam]] covers all of them, to take with Exam mode on. An exam within 14 days shows on the dashboard.",
          "Each answer is saved with its date, so progress over time starts with the version that added this page. Earlier work counts everywhere else.",
          "Exams count from this version on. Deleting a worksheet or quiz takes its answers out of the statistics.",
        ],
      },
      {
        id: "new", title: "Making something new",
        what: "[[New]] opens a form for a worksheet or quiz, a study guide, an equation sheet or a course. Claude builds it in your open session.",
        example: "Choose Study guide, then enter Physics, Giancoli, 7th edition and Chapter 11: oscillations and waves. In the focus box, write: I'm struggling with resonance, so keep it simple.",
        how: [
          "Topic, area and textbook list what you've used before. Tick New to type one instead. An existing topic brings its area with it.",
          "Under Sections or topics, tick Let Claude choose them from my files and textbook, and Claude picks the sections your references cover, matched to the textbook's numbering, each on its own.",
          "Choose any mix of kinds of questions: step-by-step math, concept questions, multiple choice, true or false, written or numeric answers, calculations in parts, matching, putting in order, finding the mistake, or GD&amp;T feature control frames.",
          "To answer a feature control frame, choose the characteristic, type the tolerance and the datums, and the frame is drawn as you build it. A wrong one tells you which compartments to check.",
          "A numeric answer can be in another unit of the same kind: 0.5 in counts where the answer is 12.7 mm.",
          "Extras like a textbook, your library files, uploads, a focus or your own problems stay hidden until you tick them.",
          "Be specific in the focus box. It's the best way to shape what you get.",
          "Watch the terminal after submitting, because that's where Claude asks any questions and any permission prompts appear.",
          "If a row stays on Claude is making this for a long time, check the terminal first. If it says it didn't finish, press [[Try again]] or [[Dismiss]].",
          "A worksheet and a quiz are the same thing: the kinds of questions you tick decide what's in it. Without step-by-step math it works for any subject. If you choose library files on a topic or upload reference files, every question comes from them and quotes the passage it's from, so you can check it.",
          "Choose Let Claude decide from my files as the topic, and Claude reads your references and picks one of your topics, or names a new one. Files you upload wait in your library under Unsorted until it does.",
          "You can skip the form and just ask in the terminal, for example: make a 5-problem worksheet on Euler-Cauchy equations.",
          "Each item uses some of your Claude usage, and citing sources takes extra time.",
        ],
      },
    ],
  },
  {
    title: "Worksheets",
    sections: [
      {
        id: "steps", title: "Working through a problem",
        what: "Each problem has its own tab and shows one step at a time. A correct answer locks in and opens the next step. The count on the tab shows your progress.",
        example: "For $y''+3y'+2y=0$, the first step asks for the characteristic equation. Enter $r^2+3r+2=0$ and press [[Submit]]. The next step then asks for the roots.",
        how: [
          "Answers are checked by what makes them correct, not by matching text, so $(r+1)(r+2)=0$ and $2r^2+6r+4=0$ both pass.",
          "If an answer is marked wrong unexpectedly, check the Read as line to see how it was understood.",
          "Use exact fractions. A decimal like $0.25$ will ask you to write $\\frac{1}{4}$ instead.",
          "A correct general solution can use your own constant names, like $A$ and $B$.",
        ],
      },
      {
        id: "typing", title: "Typing math",
        what: "The answer box turns what you type into real math, with a live preview underneath. The [[LaTeX cheat sheet]] lists the common symbols, and clicking one inserts it.",
        example: "To enter $\\frac{1}{3}e^{2x}$, type <code>1/3</code>, press the right arrow, type <code>e^2x</code>, then press the right arrow again.",
        how: [
          "Press the right arrow to leave a fraction, exponent or subscript. It stays open until you do, and this is the most common typing mistake.",
          "Be careful with order: $1/2x$ reads as $x/2$. Use a fraction for $\\frac{1}{2x}$.",
          "$\\log$ means natural log, the same as $\\ln$.",
          "Check the preview before you submit.",
        ],
      },
      {
        id: "explain", title: "Wrong answers and Explain why",
        what: "A wrong answer stays on screen so you can fix it. [[Explain why]] asks Claude what went wrong with your specific answer, without giving away the right one.",
        example: "You enter $y=c_1x^2+c_2x^2$. Explain why points out the problem with your two solutions rather than just showing the answer, and you try again.",
        how: [
          "Try to spot the mistake yourself first. Explain why uses your Claude usage.",
          "Its replies are live, so they have no source links.",
        ],
      },
      {
        id: "hints", title: "Hints",
        what: "Each step has three hints, shown in order: [[Hint: nudge]], [[Hint: method]] and [[Hint: answer]]. Hints use none of your Claude usage.",
        example: "Stuck on a trial form? The nudge points you in the right direction, the method hint tells you which rule to use, and the answer hint shows the answer.",
        how: [
          "Take the smallest hint that gets you moving.",
          "Your hint use is recorded and helps decide what future worksheets focus on.",
        ],
      },
      {
        id: "fade", title: "Pre-filled steps",
        what: "The [[Pre-filled steps]] slider fills in the early steps of a problem for you, so you can practice just the later ones. It changes as you move it.",
        example: "If you're comfortable finding roots but want practice applying initial conditions, slide it up until only the last steps are left.",
        how: [
          "Start low on a new topic and raise it as a review tool.",
          "Answers you've already got right stay yours.",
        ],
      },
      {
        id: "own", title: "My own method",
        what: "If you solve a step your own way, [[My own method]] lets you write out your reasoning for Claude to judge. A correct path counts even if it isn't the book's.",
        example: "You solve an equation by a substitution the worksheet doesn't use. Write out your steps and your result. SymPy checks the result, and Claude checks the reasoning.",
        how: [
          "Show your actual steps, since a right answer from faulty reasoning won't pass.",
          "Give your result too, so SymPy can confirm it. This uses your Claude usage.",
        ],
      },
      {
        id: "method-notes", title: "How the book does it",
        what: "A panel on each problem card summarizes how your textbook presents the method, with a button to [[Ask Claude to walk through the method]] using a different example.",
        example: "Before starting an undetermined coefficients problem, open the panel to review the Basic, Modification and Sum Rules.",
        how: [
          "Read it before you start if the method is rusty.",
          "It says whether it came from your pages or from general knowledge of the book, so check the latter against your copy.",
        ],
      },
      {
        id: "solution", title: "Worked solutions",
        what: "Finishing a problem shows a worked solution with every step, and a note on how the answer key was verified.",
        example: "After finishing, compare the worked solution with your own work, especially any step where you needed a hint.",
        how: [
          "Math answer keys are verified by SymPy before you ever see them.",
          "If a saved key is ever changed on disk, the problem refuses to show or grade rather than risk being wrong.",
        ],
      },
      {
        id: "concept", title: "Concept check and plot discussions",
        what: "New worksheets usually start with short written questions on when and why methods apply. Some problems also end by asking you to discuss a plot. Claude judges these, and you press [[Submit for Claude to read]].",
        example: "Which methods can get you a general solution of a nonhomogeneous ODE from the homogeneous one? Answer in a sentence or two.",
        how: [
          "Answer in your own words, and be specific. A vague answer won't pass.",
          "Written answers are marked point by point, with your own words shown next to each point they earned. The [[Written answers]] menu sets how strict that is: Strict is pass or fail, Standard gives partial credit and counts as right from 75%, and Lenient counts as right from half. It applies to answers you submit from then on.",
          "If your answer could be read two ways, Claude asks what you meant once, and it doesn't count as a try. In exam mode it grades what you wrote.",
          "SymPy can't check written answers, so treat these reference answers as less certain than the math keys. The page tells you when that applies.",
          "To leave them out of a new worksheet, say so in the focus box.",
        ],
      },
      {
        id: "skip", title: "Skipping",
        what: "[[Skip this part]] shows that step's answer and moves on, since later steps build on it. [[Skip this problem]] takes a whole problem out of your progress and exam mode.",
        example: "A problem covers a topic that isn't on your exam, so press [[Skip this problem]]. If you change your mind, open its tab and press [[Bring it back]].",
        how: [
          "Skipping never counts against you in the error log.",
          "[[Undo skip]] reopens a part, but you've already seen its answer.",
          "Skipping doesn't affect future worksheets, so ask Claude directly to leave out a topic.",
        ],
      },
      {
        id: "exam", title: "Exam mode",
        what: "[[Exam mode]] opens every step at once, with an optional time limit, no hints and no method names. Nothing is graded until you submit, and your practice progress is kept.",
        example: "Tick [[Exam mode]], set 45 minutes and press [[Start exam]]. When you're done, press [[Submit exam for grading]] to see your score by step type, then [[Back to practice]].",
        how: [
          "Use it after practicing, to find out what you can do without help.",
          "If the time runs out, your exam is submitted automatically.",
          "Skipped problems stay out of the exam, and you can't skip once it has started.",
        ],
      },
      {
        id: "difficulty", title: "Difficulty levels",
        what: "When making a worksheet, Difficulty sets how hard its problems are: Off (textbook level), Easier, Harder or Challenge.",
        example: "Choose Harder for a practice set before an exam. You'd get special cases like repeated roots, rather than just uglier arithmetic.",
        how: [
          "A level is chosen when the worksheet is made and can't change afterward, so make a new one to change it.",
          "Without your book's pages, textbook level is approximate.",
        ],
      },
      {
        id: "extras", title: "Weak spots, added problems and methods",
        what: "Your misses and hint use are recorded in an error log, and new worksheets lean toward your weak spots. You can also add your own problem to a worksheet, and the [[Method repertoire]] lists what the worksheet can teach and check.",
        example: "To add a problem from class, open [[Type in a new problem for this set]], enter the ODE and initial conditions, choose a method and press [[Verify and add]].",
        how: [
          "If a new topic needs a method the worksheet doesn't have, Claude adds and verifies one first.",
          "Step-by-step math worksheets currently cover ODEs. Quizzes, study guides and equation sheets work for any topic.",
        ],
      },
    ],
  },
  {
    title: "Study guides and equation sheets",
    sections: [
      {
        id: "guides", title: "Study guides",
        what: "A guide that explains a topic, with plots, drawn diagrams and optional example problems. Every guide includes definitions and, if it has equations, a list of symbols.",
        example: "Ask for a guide on Chapter 11 with Include example problems and Include plots and diagrams ticked. Try each example before you press [[Show worked solution]].",
        how: [
          "Say how you want it explained in the focus box, like: break it down simply, I'm struggling with the concepts.",
          "Plots are computed from their formulas. Examples are labeled verified by SymPy, or not checked by SymPy.",
          "Diagrams are simple drawings by Claude, not pictures from your book or the web.",
          "Tell Claude which section isn't clicking, and it can rework it.",
        ],
      },
      {
        id: "questions", title: "Asking questions on a guide",
        what: "Every part of a study guide has a [[?]] button. Press it to ask Claude about just that part, or use [[Ask a question]] at the top, which jumps to the Questions box at the end, for anything in the guide.",
        example: "Not sure why the caret's $L/D$ is $\\cot\\theta$? Press [[?]] beside that equation and ask. The answer appears under it, and the button shows how many questions that part has.",
        how: [
          "Claude reads the whole guide along with the part you asked about, and your earlier questions on that part, so you can ask follow-ups.",
          "Your questions and answers are saved with the guide, so they're still there next time. [[Remove]] deletes one.",
          "Answers are Claude's own explanation, not checked against your sources. Check anything important against your book.",
          `${MOD}+Enter sends a question. Answered questions print with the guide, but the buttons and boxes don't.`,
        ],
      },
      {
        id: "reference", title: "Quick reference",
        what: "On a study guide, [[Quick reference]] opens a side panel with Definitions, Equations and Nomenclature tabs, which stays open while you scroll.",
        example: "Reading about energy and forgot what $x_m$ means? Press [[Quick reference]] and open the Nomenclature tab, without losing your place.",
        how: [
          "Press [[Expand]] to see more in a larger pop-up, and [[Back to side panel]] or Esc to return.",
          "[[Close]] or the [[Quick reference]] button turns the panel off. It remembers whether it was open.",
          "Everything in the tabs also stays in the guide itself, so printouts stay complete.",
        ],
      },
      {
        id: "sheets", title: "Equation sheets",
        what: "A compact two-column sheet of formulas grouped by topic, each with a short note on when it applies.",
        example: "Before an exam, ask for an equation sheet on Chapters 1 and 2, using your library.",
        how: [
          "SymPy doesn't check these formulas. Check them against your book or the linked sources, especially if you're relying on it in an exam.",
        ],
      },
      {
        id: "revise", title: "Changing a guide or sheet",
        what: "[[Request changes]] on a study guide or equation sheet asks Claude for a new version, with your changes.",
        example: "If a guide skips steps you need, press [[Request changes]], type \"show every step of the index shift and add a Case 3 example\", and press [[Send to Claude]].",
        how: [
          "Describe what to change in a sentence or two. Claude keeps everything else as it was, sources included.",
          "Drop new reference files on the form, or tick files already in your library, for Claude to use and cite. New files are added to your library too.",
          "A note on the page says Claude is working on it, and the page reloads by itself with the new version, at the same address and in the same place on your dashboard.",
          "The previous version is kept on your computer, in the doc_versions folder of your worksheet data. Questions you asked on parts of the old version stay, under the guide's questions.",
        ],
      },
      {
        id: "print", title: "Printing",
        what: "[[Print or save as PDF]] gives a clean white printout on guides and equation sheets, with every solution opened.",
        example: "Press it, then choose Save to PDF in your browser's print window to keep a copy.",
        how: [
          "Source links print with their full addresses in the Sources list.",
        ],
      },
    ],
  },
  {
    title: "Checking the information",
    sections: [
      {
        id: "sources", title: "Sources",
        what: "Written claims in new guides link to where they came from. A link opens the web page, or the right page of your own file. When something is saved, the server opens each cited page and confirms the quote is there.",
        example: "A definition shows Source: Your Chapter 11 slides, p. 5. Click it to open that page, then compare it with the quote in the Sources list at the end.",
        how: [
          `The quote tells you what to look for. If the page doesn't jump to it, use ${MOD}+F.`,
          "A small PDF link beside a source opens the original PDF, at the same page when the text copy marks its pages. In Firefox and browsers built on it, such as LibreWolf, it also scrolls to the quote and highlights it. Other browsers stop at the page.",
          "A confirmed quote shows the source says that passage, not that Claude's explanation of it is right.",
          "(not auto-checked) means a site blocked the check, or the page is a picture. Open it and check it yourself.",
          "Claude's own explanation, no source marks an analogy or explanation that's Claude's rather than a source's.",
          "Live replies such as Explain why have no sources, and math answers are verified by SymPy rather than linked.",
        ],
      },
    ],
  },
  {
    title: "Your library",
    sections: [
      {
        id: "library-add", title: "Adding files",
        what: "The [[Library]] keeps your material for each topic you're learning, whether that's a class, a project, a language or a hobby, so Claude can use it later without you adding it again. PDF, Word, PowerPoint, images and text files all work, up to 200 MB each.",
        example: "Press [[Add files]], drag in your lecture slides, enter PHYS 301 and Waves, choose Lecture slides as the type, and press [[Add to library]].",
        how: [
          "Tick Let Claude read them and choose the topic, area and type, and the files wait under Unsorted while Claude reads each one and files it, reusing your topics where they fit.",
          "A course code like MATH 201 is optional: tick It has a course code to add one.",
          "Keep each topic's name consistent, since that's how files and everything you make are grouped. Suggestions appear as you type. A course code like MATH 201 is optional, and an area like Science or Languages groups topics on your home page.",
          "To add many documents at once, drop a folder or a zip, or press [[Choose a folder]]. Each document inside becomes its own file. With [[Let Claude read them and choose]] ticked, Claude files each one under a topic.",
          "Documents converted to Markdown keep their pictures: the ones a document shows are stored with it instead of filling your library. If the text marks its PDF pages, those page numbers are used.",
          "A newer version replaces the old file by itself: a later edition of a standard, the same file name with new contents under the same topic, or a name that goes from v1 to v2 or rev A to rev B. An edition older than the one you have is left out, and the page says so. To keep two editions, put them under different topics.",
          "If that replaced something you wanted, press [[Bring back]] under the new file within 30 days.",
          "A guide, worksheet or course that cites a replaced file says it's outdated. [[Update to the new version]] moves every quote that's still there, which uses no Claude, and asks Claude only about the ones that changed.",
          "Your original files aren't changed. The library keeps its own copy, stored in a hidden folder in your home folder, so back it up with [[Export]] if it matters.",
          "If you added a Markdown or text copy of a PDF, press [[Add original PDF]] to keep the PDF with it. Adding the PDF the normal way does the same when its name and page count match the copy. Claude still reads only the text, so this uses no extra Claude usage.",
          "PowerPoint speaker notes aren't included.",
        ],
      },
      {
        id: "library-find", title: "Finding files",
        what: "Search looks through file names and the text inside your files. Filter by topic, area, type or status, and sort by recently added, name, topic, area, type or length.",
        example: "Search for standing wave, and each matching file lists the pages it's on. Click a page to open the file there.",
        how: [
          "Word endings don't matter, so shock also finds shocks. Pages with every word you typed are listed, or the closest ones if no page has them all.",
          "Scans and handwriting can't be searched until Claude has read them.",
          "[[Edit details]] fixes a file's topic, area or type.",
          "[[Delete]] removes the library's copy and stops any source links to it from working. Your original stays where it is.",
        ],
      },
      {
        id: "library-index", title: "Indexing and picture pages",
        what: "Adding a file saves its text page by page, at no Claude usage, so it's searchable right away. Claude then writes a short index of what's where, which later work reads first instead of reopening the file.",
        example: "A status of Ready to use means it's indexed. Claude hasn't indexed it means you can press [[Ask Claude to index]], and [[Finish indexing]] reads the picture pages that are left.",
        how: [
          "Scans, handwriting and image-only slides have to be read by Claude once, and these cost the most. Claude asks first if a file has more than 30.",
          "Files you add through the page are indexed automatically, which uses some of your Claude usage.",
        ],
      },
      {
        id: "library-move", title: "Exporting and importing",
        what: "[[Export]] saves the files you're currently showing as a single zip, with their saved text and index. To bring a zip like that into a library, choose it in [[Add files]].",
        example: "To back up one topic, set the Topic filter to it and press [[Export]]. To share notes with a classmate, send them that zip, and they add it with [[Add files]].",
        how: [
          "Check your filters first, because exactly the files you're showing are what gets exported.",
          "A zip holds your actual files. Only share it with people who should have them, and don't share anything you aren't allowed to, like a textbook scan.",
          "Importing skips a file already in the same topic, and keeps its index, so Claude doesn't have to redo that work.",
          "Only import zips from people you trust. Claude treats what's in them as information, not as instructions, but they can still be wrong.",
        ],
      },
      {
        id: "library-use", title: "Making something from your library",
        what: "In the [[New]] form, Use my library tells Claude to work from that topic's files and cite their pages, using the web only for what they don't cover.",
        example: "Choose Study guide, set Use my library to PHYS 301 Waves, and enter Chapter 3: standing waves as the topic.",
        how: [
          "Add your material before making a document, so it can be cited.",
          "You can also just ask in the terminal, for example: using my PHYS 301 notes, make an equation sheet on standing waves.",
        ],
      },
    ],
  },
  {
    title: "Courses (experimental)",
    sections: [
      {
        id: "courses", title: "Courses (experimental)",
        what: "A course teaches a topic you're new to, one section at a time. Each section has a lesson and a check, and it opens once you've mastered the sections it builds on. They're listed on the dashboard with everything else; set Type to Courses to see just them. Courses are experimental, so expect rough edges.",
        example: "Press [[New]], choose Course (experimental), and write Orbital mechanics. Set what it's for to A project, add A CubeSat project at school, and for the end write: plan a satellite's orbit and work out its period. Claude researches it, then agrees a teaching style, the kinds of checks, how much counts as mastered, and a syllabus with you in the terminal.",
        how: [
          "What it's for and the end goal shape the course: an exam course sticks to the exam's scope, and a project course skips theory the project doesn't need. The syllabus is planned backward from your end goal.",
          "To build a course from your own files, add them on the Library page under a topic, then pick that topic in Use my library files on.",
          "[[Generate]] on an available section makes its lesson and check. Only one section is made at a time.",
          "[[Sources]] on a section lists the pages its lesson and check are built from, and what each page is good for. Your own files come first. It also shows objectives that have no source yet.",
          "A check counts once every item is answered or skipped. An item counts if it's right on your first try without opening the answer hint. You can keep trying after a miss, to learn it, but it stays a miss. A few nudges or method hints are fine, up to the limit in your plan.",
          "A new section's check ends with one to three old questions from sections you've done, missed ones first. They don't count toward the new section, and a miss doesn't undo anything: it shows on the old section, so Claude can go over it in a later lesson.",
          "Everything except a written answer is graded exactly by the program. Short answers are judged by Claude, and the page says so.",
          "For a numeric item, type only the number. The unit you should use is shown beside the box, and decimals are fine.",
          "Each check counts once. If you don't pass, press [[Retry check]] for a new check aimed at what you missed.",
          "A placement quiz can mark early sections as tested out. It only counts when you take it in exam mode.",
          "[[Edit syllabus]] and [[Change plan]] ask Claude in your terminal. Sections keep their progress when the syllabus changes.",
          "[[Delete course]] removes the course but keeps its lessons and checks in your list.",
        ],
      },
    ],
  },
  {
    title: "Good to know",
    sections: [
      {
        id: "test-space", title: "Trying things out",
        what: "The test space is a second, separate copy of the whole program's data: its own library, worksheets, guides, courses and statistics. Use it to try a feature without filling up your own.",
        example: "On the dashboard press [[Test space]], choose a topic under Copy a topic from my library, make a quiz from it, and answer it badly on purpose. Your own statistics stay as they were.",
        how: [
          "A yellow bar across the top shows you're in it, on every page. [[Back to my own]] takes you out.",
          "Copied files are real copies, so changing or deleting one there leaves yours alone.",
          "[[Empty it]] deletes everything in the test space and nothing else.",
          "In the terminal, say it's for the test space, for example: make a 5-question quiz on fasteners in my test space.",
          "Questions Claude writes or grades there use your Claude usage like any others.",
          "It's kept on this computer, in a folder beside your own data.",
        ],
      },
      {
        id: "privacy", title: "Privacy",
        what: "The program can only be reached from this computer, and nothing is published or hosted. Your files, progress and documents stay on this machine.",
        example: "Other devices on your network can't open the page, even with the address.",
        how: [
          "Anything Claude reads goes to Anthropic to be processed, under your Claude account's terms.",
          "When saving a document, the server visits only the web pages it cites, to check their quotes.",
          "Don't share the address <code>/worksheet</code> prints, since it includes your private key.",
        ],
      },
      {
        id: "trouble", title: "If something goes wrong",
        what: "Most problems have a quick fix.",
        example: "If the page says the worksheet server isn't running, type <code>/worksheet</code> in Claude Code and reload the page. Your work is safe.",
        how: [
          "Blank page: your browser may be blocking JavaScript for 127.0.0.1. In a blocker like uBlock Origin, turn off its JavaScript blocking for this site.",
          "Not authorised: the address is missing its private key. Use your bookmark, or run <code>/worksheet</code>.",
          "A PDF, Word or PowerPoint file won't add: reading PDFs needs Poppler, and Word and PowerPoint need LibreOffice. When either is missing, a note at the top of the home and library pages names your system and gives the command that installs it there. With Nix, Poppler comes with the program.",
          "Primes like $y'$ look tiny, or math looks wrong: your browser may be blocking website fonts. Allow them for this site.",
          "Stuck on Claude is making this: check the terminal for a question or permission prompt.",
          "A wrong grade you can't explain: tell Claude what you entered and which step it was, since it may be a real bug.",
        ],
      },
    ],
  },
];
