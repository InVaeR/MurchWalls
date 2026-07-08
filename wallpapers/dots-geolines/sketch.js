let circles = [];
let buffer;

// === НАСТРОЙКИ (значения по умолчанию) ===
let cellSize = 16;
let maxCircleSize = 12;

let noiseScale = 0.002;
let timeSpeed = 0.05;
let zOff = 0;

let numBands = 5;
let bandWidth = 0.02;

// Цвета палитры (можно менять через Lively)
let bgColor = [10, 20, 10];
let colDarkR = 20, colDarkG = 80, colDarkB = 30;
let colBrightR = 120, colBrightG = 255, colBrightB = 120;

let levels = [];

function setup() {
	createCanvas(windowWidth, windowHeight);
	pixelDensity(1);

	buffer = createGraphics(width, height);
	buffer.pixelDensity(1);
	buffer.noStroke();

	rebuildLevels();
	buildGrid();
}

function rebuildLevels() {
	levels = [];
	for (let i = 1; i <= numBands; i++) {
		levels.push(i / (numBands + 1));
	}
}

function buildGrid() {
	circles = [];
	for (let x = cellSize / 2; x <= width; x += cellSize) {
		for (let y = cellSize / 2; y <= height; y += cellSize) {
			circles.push({ x: x, y: y, size: 0 });
		}
	}
}

function bandStrength(n) {
	let best = 0;
	for (let i = 0; i < levels.length; i++) {
		let dist = abs(n - levels[i]);
		if (dist < bandWidth) 
		{
			let s = 1 - dist / bandWidth;
			if (s > best) best = s;
		}

	}
	return best;
}

function updateBuffer(dt) {
	zOff += timeSpeed * dt;

	buffer.background(bgColor[0], bgColor[1], bgColor[2]);

	for (let c of circles) {
		let n = noise(c.x * noiseScale, c.y * noiseScale, zOff);
		let s = bandStrength(n);
		c.size = s * maxCircleSize;

		if (c.size > 0.5) {
			let r = lerp(colDarkR, colBrightR, s);
			let g = lerp(colDarkG, colBrightG, s);
			let b = lerp(colDarkB, colBrightB, s);
			buffer.fill(r, g, b);
			buffer.ellipse(c.x, c.y, c.size, c.size);
		}
	}
}

function draw() {
	let dt = deltaTime / 1000;
	// ограничим dt, чтобы анимация не "прыгала" при лагах/сворачивании
	dt = constrain(dt, 0, 0.1);
	updateBuffer(dt);
	image(buffer, 0, 0, width, height);
}

function windowResized() {
	resizeCanvas(windowWidth, windowHeight);
	buffer.remove();
	buffer = createGraphics(width, height);
	buffer.pixelDensity(1);
	buffer.noStroke();
	buildGrid();
}

// =====================================================
// Получение настроек из Lively Wallpaper
// name — ключ из LivelyProperties.json
// val  — значение
// =====================================================
function livelyPropertyListener(name, val) {
	switch (name) {
		case "cellSize":
			cellSize = val;
			buildGrid();
			break;
		case "maxCircleSize":
			maxCircleSize = val;
			break;
		case "noiseScale":
			noiseScale = val / 1000; // слайдер в "тысячных"
			break;
		case "timeSpeed":
			timeSpeed = val / 100;   // слайдер в "сотых"
			break;
		case "numBands":
			numBands = val;
			rebuildLevels();
			break;
		case "bandWidth":
			bandWidth = val / 1000;
			break;
		case "bgColor":
			bgColor = hexToRgb(val);
			break;
		case "darkColor":
			let d = hexToRgb(val);
			colDarkR = d[0]; colDarkG = d[1]; colDarkB = d[2];
			break;
		case "brightColor":
			let br = hexToRgb(val);
			colBrightR = br[0]; colBrightG = br[1]; colBrightB = br[2];
			break;
	}
}

// Lively передаёт цвет в формате "#RRGGBB"
function hexToRgb(hex) {
	hex = hex.replace('#', '');
	let r = parseInt(hex.substring(0, 2), 16);
	let g = parseInt(hex.substring(2, 4), 16);
	let b = parseInt(hex.substring(4, 6), 16);
	return [r, g, b];
}

document.addEventListener("visibilitychange", () => { if (document.hidden) noLoop(); else loop(); });