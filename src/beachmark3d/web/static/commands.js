// Every command of the program, once. The command bar, the menus, the search, the tips, the keys and
// their list are all made from this table, so that none can get lost or say something else.
//
// [id, word on its button, full name, icon, {key, also, tip, needs, why}]
//   key, also  the key that is shown, and a second one that does the same
//   tip        what it does, where the name does not say it
//   needs      words from NEEDS below, or one of MODULES: a part of the program that is still to come.
//              Every command needs an open design as well, but for those with "free".
//   why        what the tip says when it is grey, where the need alone does not say it well
export const COMMANDS = [
  // File and program
  ["newmech", "New mechanism", "New mechanism", "joint", { needs: "free", tip: "Draw pivots, links, slides and gears on a plane, and test what you drew" }],
  ["changehere", "Edit mechanism", "Edit the mechanism", "caliper", { tip: "Opens a mechanism drawn here in the plane again" }],
  ["open", "Open", "Open", "open", { key: "Ctrl+O", needs: "free", tip: "An assembly from 3D Builds with its parts, or a zip of them" }],
  ["solidworks", "SolidWorks", "Bring in an assembly from SolidWorks", "import", { key: "Ctrl+I", needs: "free solidworks", tip: "Parts and how they are put together. You see how each joint was read before it is used" }],
  ["changesheet", "For SolidWorks", "The changes to make in SolidWorks, ticked off as they arrive", "list", { needs: "solidworks", why: "Only for a design from SolidWorks", tip: "Part, size, from, to and why" }],
  ["readjoints", "Joints read", "Show the joints read from SolidWorks", "list", { needs: "solidworks", why: "Only for a design from SolidWorks" }],
  ["recent", "Recent", "Open something recent", "clock", { needs: "free recent", tip: "What was open before, with its setup as you left it" }],
  ["example", "Examples", "Open an example", "gear", { needs: "free", tip: "Mechanisms that come with the program" }],
  ["clearrecent", "Clear", "Clear the recent list", "close", { needs: "free recent", tip: "Asks first where a setup is not in a file" }],
  ["addfile", "Add a part", "Add a missing file, or swap a shape", "plus", { tip: "A part file that is missing, or an STL that takes the place of one drawing" }],
  ["kept", "Earlier work", "Earlier work on this design", "loop", { needs: "kept idle", tip: "Where this design was changed here before" }],
  ["save", "Save setup", "Save the setup", "save", { tip: "Writes the setup to its .toml file" }],
  ["saveas", "Save setup as", "Save the setup as", "save", { tip: "Under another name" }],
  ["newproject", "New", "New project", "plus", { needs: "free", tip: "Closes what is open and goes back to the start" }],
  ["openproject", "Open project", "Open a project", "open", { needs: "free", tip: "A .beach file: design, setup, tests, views and notes" }],
  ["saveproject", "Save project", "Save the project", "save", { key: "Ctrl+S", needs: "free" }],
  ["saveview", "Save view", "Save this view", "home", { needs: "drawn", tip: "The camera, the cut and the hidden parts, under a name" }],
  ["pinnote", "Pin note", "Pin a note on a part", "callout", { needs: "drawn", tip: "Click the place, then type" }],
  ["viewsnotes", "Views and notes", "Saved views and notes", "list", {}],
  ["saveprojectas", "Save project as", "Save the project as", "save", { key: "Ctrl+Shift+S", needs: "free", tip: "Under another name" }],
  ["savedparts", "Changed parts", "Save the changed parts", "part", { needs: "changes", tip: "A zip of the design with the sizes you changed" }],
  ["undo", "Undo", "Undo", "undo", { key: "Ctrl+Z", needs: "idle undo", tip: "Right click for the list of steps" }],
  ["redo", "Redo", "Redo", "redo", { key: "Ctrl+Y", also: "Ctrl+Shift+Z", needs: "idle redo" }],
  ["run", "Run test", "Run the test", "run", { key: "Ctrl+Enter", needs: "idle", tip: "Works out the motion and the forces, checks every joint and part, and says what fails first" }],
  ["stop", "Stop", "Stop the test", "stop", { key: "Ctrl+.", needs: "testing", tip: "Keeps the test before" }],
  ["samples", "Samples", "Samples: 200, 400 or 1,500", "settings", { tip: "How often the test is worked out, each time with other values for the uncertain inputs. More take longer and give steadier shares" }],
  ["search", "Find a command", "Find a command, a part or a size", "search", { key: "Ctrl+K", needs: "free", tip: "Type what you want, or a size and its new value: face width 12" }],
  ["wsnext", "Next tab", "Next tab of commands", "chevron", { key: "Ctrl+PageDown" }],
  ["wsback", "Tab before", "Tab before", "chevron", { key: "Ctrl+PageUp" }],
  ["left", "Design pane", "Design and properties", "sidebar", { key: "Ctrl+1", tip: "Shows or hides the pane at the left" }],
  ["bottom", "Lower pane", "Motion, messages and tests", "dock-bottom", { key: "Ctrl+2", tip: "Shows or folds the pane under the model" }],
  ["right", "Right pane", "Results pane", "dock-right", { key: "Ctrl+3", tip: "Shows or hides the pane at the right" }],
  ["usual", "Usual layout", "Usual layout", "fit", { tip: "Puts every pane back where it was, and as wide" }],
  ["slim", "Command bar in one row", "Command bar in one row", "dock-top", { needs: "free", tip: "Gives the model more height. A double click on a tab does it too" }],
  ["theme", "Theme", "Theme: light, dark or as the system", "theme", { needs: "free" }],
  ["units", "Units", "Units: metric or inch", "ruler", { needs: "units", tip: "Any field also takes another unit typed in" }],
  ["area", "Next area", "Next area", "sidebar", { key: "F6", needs: "free" }],
  ["areaback", "Area before", "Area before", "sidebar", { key: "Shift+F6", needs: "free" }],
  ["help", "Help", "Help on what is in use", "question", { key: "F1", needs: "free", tip: "About the command under the pointer, the field, or the failure chosen" }],
  ["tour", "Tour", "Two-minute tour", "play", { needs: "free", tip: "Look, move, test, read, change and compare, on a small mechanism" }],
  ["keys", "Keyboard shortcuts", "Keyboard shortcuts", "keyboard", { key: "?", needs: "free", tip: "Every key, to see, change or print, and the quick toolbar" }],
  ["checksdoc", "How the checks work", "How the checks work", "report", { needs: "free", tip: "Formulas, limits and sources" }],
  ["about", "About", "About BeachMark3D", "info", { needs: "free" }],

  // What if
  ["broke", "It broke", "Something broke: did the test see it coming", "break", { tip: "Say what broke and when, and see what each thing would have had to be" }],
  ["slack", "Slack", "Play at the output", "measure", { tip: "How loose the machine is, new and after so many hours, from its clearances and wear" }],
  ["jam", "If it jams", "What breaks if it jams", "stall", { tip: "Something blocks the output: how hard the motor then pushes, and what gives way" }],

  // Design
  ["sizes", "Sizes", "Sizes of the part", "ruler", { needs: "part", tip: "What of the part can be changed, with the size it was drawn with" }],
  ["material", "Material", "Material of the part", "material", { needs: "part", tip: "Joints and gears that had the old material go with it" }],
  ["library", "Library", "Materials library", "library", { needs: "library", tip: "Strength, friction, wear and heat of each material, with its source" }],
  ["parts", "Parts list", "Parts list: what to print and what to buy", "table", { tip: "Each part with how many, its material, mass and longest side, and the cost from your price per kg" }],
  ["weigh", "Weigh it", "Weigh it against SolidWorks", "mass", { needs: "solidworks", why: "Only for a design from SolidWorks", tip: "Its mass of each part beside what was read here" }],
  ["mass", "Mass and centre", "Mass and centre of mass", "mass", { needs: "mass part", tip: "Worked out from the drawing, or as you weighed it" }],
  ["gap", "Smallest gap", "Smallest gap while moving", "measure", { needs: "drawn", tip: "The closest that two parts come which are not joined, over one cycle" }],
  ["move", "Move by hand", "Move a joint by hand", "turn", { needs: "move joint", tip: "Drag the mechanism through its travel without a test" }],
  ["clashes", "Clashes", "Find parts that run into each other", "clash", { needs: "clashes", tip: "Over the whole cycle. Every test does this too" }],
  ["designs", "Compare designs", "Compare with another design", "compare", { needs: "designs", tip: "Two files side by side: sizes, materials and the answer" }],
  ["export", "Export", "Export shapes", "export", { key: "Ctrl+E", needs: "export", tip: "STL or 3MF of one part or all, as changed" }],
  ["resetall", "As drawn", "Put every size back as drawn", "caliper", { needs: "changes", why: "Every size is as drawn", tip: "Takes back the sizes you typed. Undo returns them" }],
  ["filter", "Filter the list", "Filter the design list", "search", { key: "/" }],

  // Set up
  ["drive", "Drive", "Drive a joint", "motor", { key: "D", tip: "The joint that moves the rest, its speed, and the motor or servo behind it" }],
  ["motors", "Motors", "Choose a motor", "motor", { tip: "Real motors and servos with their makers' figures, each judged on this design" }],
  ["output", "Output", "What should move, and how far", "output", { needs: "wanted", tip: "So that the test can say whether it gets there" }],
  ["load", "Load", "Add a load", "load", { key: "L", tip: "A force or a twisting moment on a part: steady, against the motion, or changing through the cycle" }],
  ["noload", "No load", "Nothing pushes on it", "noload", { tip: "Says so on purpose, instead of leaving it open" }],
  ["gravity", "Gravity", "Which way is down", "gravity", { tip: "Taken as −Z until you say otherwise" }],
  ["joint", "Joint", "Kind of joint", "joint", { key: "K", needs: "joint", tip: "How the chosen joint is made: a pin in a bush, a bearing, a sliding guide, a screw and nut" }],
  ["fasten", "Fixed joint", "Check a fixed joint", "fixed", { tip: "Fastening screws or a press fit that hold two parts" }],
  ["gears", "Gear pair", "Add a gear pair", "gear", { tip: "Two wheels that mesh: module, teeth and width" }],
  ["belts", "Belt", "Add a belt or chain", "gear", { tip: "A belt or chain between two shafts, one joint of which follows the other" }],
  ["check", "Check a part", "Check a part as a bar or a shaft", "check", { needs: "part", tip: "Adds bending, buckling and cracking of the part itself" }],
  ["jobs", "Jobs", "Jobs and starts", "history", { tip: "Several uses of the one machine, each with its share of the running time, and starts and stops" }],
  ["life", "Running time", "How long it should last", "clock", {}],
  ["room", "Room", "Air temperature around it", "temperature", {}],
  ["nextopen", "What is needed", "Next answer that is missing", "warning", { key: "N", needs: "open", tip: "Goes to the next field the test cannot do without" }],

  // Results
  ["first", "First failure", "Look at what fails first", "callout", { needs: "failures", tip: "Moves the view to the place" }],
  ["works", "Does it work?", "Does it work?", "check", { needs: "test", tip: "Whether it turns, reaches, fits and is strong enough to start" }],
  ["failures", "Failures", "All failures", "list", { needs: "test", tip: "In the order in which they come first" }],
  ["unassessed", "Not assessed", "What could not be assessed", "question", { needs: "test", tip: "And what each needs from you. It never counts as a pass" }],
  ["inputs", "Inputs that matter", "Inputs that matter most", "settings", { needs: "test", tip: "The assumed values that would change the answer" }],
  ["how", "How it was tested", "How it was tested", "info", { needs: "test", tip: "Samples, method and limits" }],
  ["runup", "Run-up", "Run-up and impact", "motor", { needs: "design", tip: "Speed from rest, stalls, landings and end stops, followed through time" }],
  ["changes", "Changes", "What to change", "changes", { needs: "test", tip: "Each one was tried on the whole mechanism. Apply it from the list" }],
  ["cycle", "One cycle", "Play one cycle", "loop", { needs: "motion", tip: "The motion, with forces as they come and go" }],
  ["wholelife", "Whole life", "Play the whole life", "life", { needs: "test", tip: "How far each failure has got, hour by hour. An illustration of the median estimate" }],
  ["plot", "Plot", "What the chart shows", "plot", { needs: "test", tip: "Motor torque, or the force at a joint" }],
  ["against", "Compare", "Compare with an earlier test", "compare", { key: "C", needs: "two-tests", tip: "What changed, and what it did" }],
  ["goback", "Go back", "Go back to an earlier test", "history", { needs: "two-tests quiet", tip: "Its setup and sizes come back. Undo returns" }],
  ["copytext", "Copy as text", "Copy the failure as text", "copy", { key: "Ctrl+Shift+C", needs: "failures", tip: "The chosen failure in one line, else the first" }],

  // Study
  ["sweep", "Sweep", "Sweep a size or a setting", "sweep", { key: "W", needs: "study", tip: "One value from a to b, with a test at each" }],
  ["sweep2", "Two at once", "Sweep two values as a map", "map", { needs: "study", tip: "Every pair of the two, coloured by reserve" }],
  ["optimise", "Optimise", "Find the best values", "optimise", { needs: "study test", tip: "Name what may change and what must hold. It proposes, you apply" }],
  ["targets", "Targets", "Say what good means", "target", { needs: "design", tip: "A reserve and a mass to meet. The results open with met, not met or can't say" }],
  ["swapmat", "Materials", "Try every material for a part", "material", { needs: "study part" }],
  ["keep", "Use this value", "Put the chosen value into the design", "check", { needs: "study", why: "Choose a point of the sweep first" }],
  ["table", "As a table", "Values as a table", "table", { needs: "study", why: "Run a sweep first" }],
  ["csv", "Save the table", "Save the table", "export", { needs: "study", why: "Run a sweep first" }],

  ["clutches", "Clutches", "Clutches and gears", "fixed", { needs: "design", tip: "Friction clutches, brakes and one-way clutches, and what each gear engages" }],
  ["everygear", "Every gear", "Test every gear", "table", { needs: "shift quiet", tip: "Each gear in turn: its ratio and what fails first in it" }],

  // Report
  ["html", "Report", "Save the report as a web page", "report", { needs: "fresh", tip: "One file that opens anywhere: the answer, what was assumed, and a picture" }],
  ["working", "Working", "Show the working", "report", { needs: "failures", tip: "Each sum of a result, with its numbers, its formulas and where they come from" }],
  ["numbers", "Numbers", "Numbers and reasons", "table", { needs: "fresh", tip: "Every number the test used, what the answer becomes at each end of its range, and why you think it is right" }],
  ["contents", "Contents", "What the report holds", "list", { needs: "sheet fresh" }],
  ["notes", "Title and notes", "Title and notes of the report", "text", { needs: "sheet fresh" }],
  ["reportagainst", "Compare with", "Put an earlier test beside it in the report", "compare", { needs: "sheet two-tests fresh" }],
  ["print", "Print", "Print, or save as PDF", "print", { key: "Ctrl+P", needs: "fresh", tip: "The report, on A4 or Letter as the printer is set" }],
  ["json", "Results as data", "Save the results as data", "data", { needs: "fresh", tip: "JSON, as the command line writes it" }],
  ["drawing", "Drawing", "Drawing sheet", "drawing", { needs: "drawn", tip: "Views to scale with sizes, balloons and the parts list, to print or save" }],
  ["picture", "Picture", "Save a picture", "picture", { needs: "drawn", tip: "As on screen, square, wide or 4K. The background can go" }],
  ["film", "Film", "Save a film", "film", { needs: "film drawn quiet", tip: "8 seconds, once round the mechanism while it moves" }],
  ["apart", "Coming apart", "Film of it coming apart", "explode", { needs: "filmapart film drawn quiet", tip: "The exploded view as a moving picture" }],
  ["cancelfilm", "Cancel the film", "Cancel the film", "stop", { needs: "filming", tip: "Escape does it too" }],

  // View
  ["solid", "Solid", "Parts as designed", "solid", { key: "1", needs: "drawn" }],
  ["reserve", "Reserve", "Painted by reserve", "heat", { key: "2", needs: "drawn fresh", tip: "How far each place is from failing. Not a stress map" }],
  ["stress", "Stress", "Stresses in a part", "heat", { needs: "drawn idle", tip: "Finite elements on one part, with the loads the mechanism puts on it" }],
  ["clear", "Transparent", "Transparent parts", "glass", { key: "3", needs: "drawn", tip: "So that joints and forces show" }],
  ["wire", "Wireframe", "Edges only", "wire", { key: "4", needs: "drawn", tip: "The edges of the parts, without their faces" }],
  ["forces", "Forces", "Forces", "forces", { key: "G", needs: "drawn", tip: "Loads, and the force at each joint as it moves" }],
  ["joints", "Joints", "Joints and their axes", "joints", { key: "J", needs: "drawn" }],
  ["paths", "Paths", "Path of each joint", "paths", { key: "P", needs: "drawn" }],
  ["labels", "Callouts", "Numbers of the failures on the model", "callout", { key: "B", needs: "labels drawn fresh" }],
  ["section", "Section", "Cut the model open", "section", { key: "S", needs: "drawn", tip: "Across X, Y or Z" }],
  ["exploded", "Exploded", "Exploded view", "explode", { key: "E", needs: "drawn" }],
  ["balloons", "Balloons", "Numbered balloons, as in the parts list", "balloon", { needs: "drawn", tip: "On the model, pointing at each kind of part" }],
  ["measure", "Measure", "Measure between two places", "measure", { key: "M", needs: "measure drawn", tip: "Distance, angle or diameter. Click a face, an edge or a hole" }],
  ["grid", "Grid", "Grid on the floor", "grid", {}],
  ["fit", "Fit", "Fit the model in the view", "fit", { key: "F", needs: "drawn" }],
  ["home", "First view", "First view", "home", { key: "Home", needs: "drawn", tip: "The cube has the six sides" }],
  ["zoomarea", "Zoom to area", "Zoom to a box you draw", "search", { key: "Shift+Z", needs: "drawn", tip: "Drag a box over the model" }],
  ["views", "Views", "Standard views", "home", { needs: "drawn" }],
  ...["Front", "Back", "Left", "Right", "Top", "Bottom", "Isometric"].map((side, i) =>
    [`view${side.toLowerCase()}`, side, `${side} view`, "home", { key: `Alt+${i + 1}`, needs: "drawn" }]),

  // On what is chosen: right click, and beside it in the view
  ["stdparts", "Standard parts", "Standard parts", "part", { needs: "free", tip: "Bearings, screws, pins and bushes with their sizes and ratings, and which bearing lasts here" }],
  ["printerfit", "Printer fit", "Your printer's fit", "ruler", { needs: "free", tip: "Print a small gauge once, and every fit uses what your printer loses" }],
  ["props", "Properties", "Properties", "settings", { key: "Alt+Enter", needs: "chosen" }],
  ["look", "Look at it", "Look at it", "target", { key: "Z", needs: "chosen drawn" }],
  ["axis", "Along its axis", "Look along its axis", "axis", { needs: "jointed drawn" }],
  ["itsfail", "Its failures", "Its failures", "overheat", { needs: "chosen test" }],
  ["hide", "Hide or show", "Hide or show the part", "eye-off", { key: "H", needs: "part" }],
  ["hideothers", "Hide the others", "Hide the others", "eye", { key: "Shift+H", needs: "part" }],
  ["showall", "Show all", "Show all parts", "eye", { key: "Alt+H", needs: "hidden" }],
  ["drivethis", "Drive this joint", "Drive this joint", "motor", { needs: "joint", tip: "Makes the chosen joint the one that is driven" }],
  ["uncheck", "Stop checking it", "Stop checking it", "close", { key: "Delete", needs: "chosen" }],
  ["rename", "Rename", "Rename", "text", { key: "F2", needs: "rename chosen", tip: "In this program only. The file keeps its own name" }],
  ["alike", "Alike joints", "Give alike joints the same values", "joints", { needs: "alike joint" }],
  ["none", "Choose nothing", "Choose nothing", "pick", { key: "Escape", needs: "chosen" }],
  ["play", "Play", "Play or pause", "play", { key: "Space", needs: "motion" }],
].map(([id, word, name, icon, { key = "", also = "", tip = "", needs = "", why = "" }]) =>
  ({ id, word, name, icon, key, also, tip, why, needs: needs.split(" ").filter(Boolean) }));

/** The tabs of the command bar. Each is a workspace: its commands, and how the panes stand. */
export const WORKSPACES = [
  ["design", "Design", "The parts: their files, sizes and materials"],
  ["setup", "Set up", "What drives it, what it works against, and how its joints are made"],
  ["results", "Results", "What fails first, why, and what would help"],
  ["study", "Study", "One size over a range, or the best of several"],
  ["report", "Report", "The answer on paper, as a picture, a film or data"],
];

/** What stands in the command bar, tab by tab: [name of the group, how soon it gives way (4 first),
 *  commands]. "+" is a large button, "~" one in a wide window; the others stand three in a column. */
export const BAR = {
  design: [
    ["File", 1, "+newmech +open +solidworks openproject saveproject example ~addfile changehere"],
    ["Part", 1, "+sizes +material ~hide hideothers showall"],
    ["Look into", 3, "+measure mass weigh clashes gap move"],
    ["Data", 4, "+library stdparts parts filter resetall rename units"],
    ["Beside another", 4, "+designs"],
    ["Take out", 4, "+export"],
  ],
  setup: [
    ["Motion", 1, "+drive +motors ~life ~room output drivethis jobs"],
    ["Loads", 2, "+load ~gravity noload"],
    ["Joints and parts", 3, "+joint +gears +belts +check stdparts ~fasten clutches printerfit uncheck alike"],
    ["Answers", 4, "nextopen resetall kept"],
  ],
  results: [
    ["Show", 1, "+reserve +stress +first"],
    ["Play", 2, "+cycle +wholelife +runup ~plot"],
    ["Read", 4, "works failures unassessed inputs how working copytext"],
    ["Improve", 1, "+changes +against ~goback changesheet targets"],
    ["What if", 3, "slack jam broke"],
    ["Report", 4, "+html"],
  ],
  study: [
    ["Try many", 1, "+sweep +sweep2 +optimise +swapmat everygear"],
    ["Aim", 2, "targets"],
    ["Take over", 2, "+keep table csv"],
    ["Tests", 3, "+against goback"],
  ],
  report: [
    ["Report", 1, "+html numbers contents notes reportagainst"],
    ["Pictures", 2, "drawing +picture +film apart balloons"],
    ["Files", 3, "+print save savedparts json"],
    ["Mark up", 2, "saveview pinnote viewsnotes"],
  ],
};

/** The menus. "-" is a line; "recent:" puts the items of that command in place, under its name. */
export const MENUS = {
  file: "newmech newproject - open openproject solidworks - recent: - example: - saveproject saveprojectas save saveas savedparts - changehere kept readjoints changesheet weigh - export html print drawing picture film json",
  view: "saveview pinnote viewsnotes - solid reserve clear stress wire - forces joints paths labels grid - section exploded balloons measure - fit zoomarea home views: look axis - left right bottom slim usual - theme:",
  views: "viewfront viewback viewleft viewright viewtop viewbottom viewisometric",
  help: "help tour keys checksdoc about",
  body: "sizes material look itsfail - hide hideothers showall - check uncheck rename",
  joint: "props look axis itsfail - drivethis alike rename uncheck",
  mode: "look props changes - wholelife copytext",
  model: "fit home showall - forces joints paths labels section exploded grid",
};

/** What a command can need: whether it is there, and what to say when it is not. */
export const NEEDS = {
  free: [() => true, ""],
  design: [(app) => app.state.design, "Open a design first"],
  drawn: [(app) => app.solids?.size, "The parts are not drawn yet"],
  recent: [(app) => app.recent?.length, "Nothing opened yet"],
  kept: [(app) => app.state.kept, "No earlier work on this design"],
  undo: [(app) => app.canUndo(), "Nothing to undo"],
  redo: [(app) => app.canRedo(), "Nothing to redo"],
  idle: [(app) => app.state.busy !== "Testing", "Not while a test runs"],
  quiet: [(app) => !app.state.busy, "Not while something else is being worked out"],
  testing: [(app) => app.state.busy === "Testing", "No test is running"],
  filming: [(app) => app.state.filming, "No film is being made"],
  film: [(app) => app.canFilm, "Not in this browser"],
  changes: [(app) => Object.keys(app.state.params ?? {}).length, "No sizes changed"],
  open: [(app) => app.open?.().length, "Every answer that is needed has been given"],
  test: [(app) => app.state.result, "Run a test first"],
  failures: [(app) => app.state.result?.report?.ranking?.length, "Run a test first"],
  fresh: [(app) => app.state.result && !app.state.stale, "Run a test first"],
  "two-tests": [(app) => app.state.tests?.length > 1, "Needs two tests. Change something and run it again"],
  motion: [(app) => app.state.design?.motion || app.state.result?.motion, "Nothing moves yet"],
  chosen: [(app) => app.state.selected, "Choose a part or a joint first"],
  part: [(app) => app.state.selected?.kind === "body", "Choose a part first"],
  jointed: [(app) => jointOf(app), "Choose a joint first"],
  joint: [(app) => jointOf(app) && jointOf(app).kind !== "fixed", "Choose a joint that moves first"],
  hidden: [(app) => app.state.hidden?.size, "Nothing is hidden"],
  shift: [(app) => app.state.design && Object.keys(app.state.loadcase?.shift ?? {}).length, "No gears are set up. Add a clutch in Set up"],
};
export const OLD = "The results are out of date. Run the test again";

const jointOf = ({ state: { design, selected } }) =>
  selected?.kind === "joint" && design?.joints.find((j) => j.name === selected.name);

/** Parts of the program that are still to come. A command that needs one is not shown anywhere
 *  until that part has called `app.provide` for it. */
export const MODULES = {
  solidworks: "opening SolidWorks files", units: "inch units", library: "the materials library",
  mass: "weighing a part", move: "moving by hand", clashes: "looking for clashes without a test",
  designs: "comparing two designs", export: "exporting shapes", study: "the Study workspace",
  filmapart: "filming it coming apart", sheet: "the report on screen",
  labels: "switching the numbers off", wanted: "saying what should move", measure: "measuring", rename: "own names", alike: "alike joints together",
};

const BY = new Map(COMMANDS.map((c) => [c.id, c]));
export const command = (id) => BY.get(id);
export const keyOf = (id) => BY.get(id).key;

const EVENTS = ["design", "solids", "loadcase", "result", "busy", "view", "history", "saved", "openable", "kept",
  "select", "visibility", "clock", "filming", "motion", "workspace", "layout", "shown", "theme", "changes"];

/** Gives the app its commands:
 *  app.provide(id, run)  or  app.provide(id, {run, can, on, items, tip})  says what one does. The
 *    last to provide it wins, so a new pane takes over from what stood in for it.
 *      run(detail)  does it; `detail` is what the caller passed, often nothing
 *      can()        true, or the words that say why it cannot be done now
 *      on()         whether it is on, for a command that switches something
 *      items()      the menu it opens instead of `run`, in the form that openMenu in menus.js takes
 *      tip()        what the tip says now, instead of the words in the table
 *  app.has(id)    whether it is in the program: something provides it
 *  app.can(id)    whether it can be done now; app.why(id) says why not, "" when it can
 *  app.isOn(id), app.items(id), app.tip(id)  the answers of on(), items() and tip()
 *  app.switches(id), app.opens(id)  whether it is one that switches, or one that opens a menu
 *  app.do(id, detail)  does it, or says why not. Returns whether it did.
 *    `detail.at` is the button that was pressed; a menu opens under it.
 *  The event "commands" comes, once for all that happened together, when any answer may differ. */
export function mountCommands(app, openItems) {
  const given = new Map();
  let told = false;
  const tell = () => {
    if (told) return;
    told = true;
    queueMicrotask(() => {
      told = false;
      app.emit("commands");
    });
  };

  app.provide = (id, what) => {
    if (!BY.has(id)) throw new Error(`no command called ${id}`);
    given.set(id, typeof what === "function" ? { run: what } : what);
    tell();
  };
  app.has = (id) => given.has(id);
  app.why = (id) => {
    const { needs, why } = BY.get(id);
    const own = given.get(id);
    if (!own) return `Not in this version: ${MODULES[needs.find((n) => MODULES[n])] ?? id}`;
    for (const need of needs.includes("free") ? needs : ["design", ...needs]) {
      if (MODULES[need] || NEEDS[need][0](app)) continue;
      return need === "fresh" && app.state.result ? OLD : (need !== "design" && why) || NEEDS[need][1];
    }
    const can = own.can?.() ?? true;
    return can === true ? "" : can || why || "Not now";
  };
  app.can = (id) => !app.why(id);
  app.isOn = (id) => Boolean(given.get(id)?.on?.());
  app.switches = (id) => Boolean(given.get(id)?.on);
  app.opens = (id) => Boolean(given.get(id)?.items);
  app.items = (id) => given.get(id)?.items?.() ?? [];
  app.tip = (id) => given.get(id)?.tip?.() ?? BY.get(id).tip;
  app.do = (id, detail) => {
    const why = app.why(id);
    if (why) app.say(why);
    else if (app.opens(id)) openItems(id, app.items(id), detail?.at);
    else given.get(id).run(detail);
    return !why;
  };
  for (const event of EVENTS) app.on(event, tell);
}
