class Character {
  constructor(x, y, speedPxPerSec, changeProbability, brightness, isLeading) {
    this.x = x;
    this.y = y;
    this.speed = speedPxPerSec;
    this.changeProbability = changeProbability;
    this.char = this.getRandomMatrixChar();
    this.brightness = brightness;
    this.isLeading = isLeading;
  }

  getRandomMatrixChar() {
    const matrixChars = " 0123456789abcdefghijklmnopqrstuvwxyz|:+*_=<>";
    return matrixChars.charAt(Math.floor(Math.random() * matrixChars.length));
  }

  update(dt) {
    this.y += this.speed * dt;

    if (Math.random() < this.changeProbability * dt * 60) {
      this.char = this.getRandomMatrixChar();
    }
  }

  show() {
    const realY = Math.floor(this.y / config.textSize) * config.textSize;
    
    if (this.isLeading) {
      // Ведущий символ
      fill(180, 255, 200);
      
      drawingContext.shadowColor = "rgba(180,255,200,0.6)";
      drawingContext.shadowBlur = 20;
    } else {
      // Обычные символы
      fill(0, 255, 70, this.brightness);
      drawingContext.shadowBlur = 0;
    }

    text(this.char, this.x, realY);
    
    // Сброс тени после отрисовки
    drawingContext.shadowBlur = 0;
  }
}