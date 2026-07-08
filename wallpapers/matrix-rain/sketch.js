const config = {
	textSize: 30,
	columnWidth: 30,
	frameRate: 60,
	minSpeed: 150, // px/sec 200 better but harder
	maxSpeed: 400, // px/sec
	debugLog: false,
};

let matrixFont;

function preload() {
	// Matrix Code NFI
	matrixFont = null;
	matrixFont = loadFont('https://fonts.cdnfonts.com/s/11243/matrix code nfi.woff');
}

let rainDrops = [];

function setup() {
	createCanvas(windowWidth, windowHeight);
	frameRate(config.frameRate);
	
	if (matrixFont) {
		textFont(matrixFont);
	} else {
		textFont('Consolas');
		print("Font not load")
	}
	
	textSize(config.textSize);
	textAlign(CENTER, CENTER);

	initializeRainDrops();
}

function initializeRainDrops() {
  rainDrops = [];
  const columns = Math.ceil(width / config.columnWidth);
  for (let i = 0; i < columns; i++) {
    rainDrops.push(new RainDrop(i * config.columnWidth));
  }
}

function draw() {
  background(10, 20, 10, 90);
  let dt = Math.min(deltaTime / 1000, 0.1);

  checkAndCreateNewRainDrops();

  for (let rainDrop of rainDrops) {
    rainDrop.update(dt);
    rainDrop.show();
  }

  removeFinishedRainDrops();
  
  // DEBUG
	if (config.debugLog && frameCount % 60 === 0) {
		console.log(`FPS: ${frameRate().toFixed(1)}, RainDrops: ${rainDrops.length}, Total chars: ${rainDrops.reduce((sum, drop) => sum + drop.characters.length, 0)}`);
	}
}


function checkAndCreateNewRainDrops() {
  for (let i = 0; i < rainDrops.length; i++) {
    const drop = rainDrops[i];
    if (drop.isReady() && !drop.hasReplacement) {
      rainDrops.push(new RainDrop(drop.x));
      drop.hasReplacement = true;
    }
  }
}

function removeFinishedRainDrops() {
  for (let i = rainDrops.length - 1; i >= 0; i--) {
    if (rainDrops[i].isFinished()) {
      rainDrops.splice(i, 1);
    }
  }
}

function windowResized() {
  resizeCanvas(windowWidth, windowHeight);
  initializeRainDrops();
}

document.addEventListener("visibilitychange", () => { if (document.hidden) noLoop(); else loop(); });