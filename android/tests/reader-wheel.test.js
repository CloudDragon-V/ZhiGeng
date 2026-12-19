const test=require('node:test');
const assert=require('node:assert/strict');
const {createReaderWheelGate}=require('../assets/app.js');
const event=(now,atBottom=true,extra={})=>({now,atBottom,deltaY:120,...extra});
test('long article reaches bottom without skipping; a fresh gesture advances',()=>{
  const gate=createReaderWheelGate();
  assert.equal(gate.consume(event(0,false)),0);
  assert.equal(gate.consume(event(80)),0);
  assert.equal(gate.consume(event(399)),0);
  assert.equal(gate.consume(event(720)),1);
});
test('short article advances once per gesture with a 600ms cooldown',()=>{
  const gate=createReaderWheelGate();
  assert.equal(gate.consume(event(0)),1);
  for(const now of [20,100,260,580,610])assert.equal(gate.consume(event(now)),0);
  assert.equal(gate.consume(event(950)),1);
});
test('pixel deltas accumulate and line/page deltas normalize',()=>{
  const gate=createReaderWheelGate();
  assert.equal(gate.consume(event(0,true,{deltaY:20})),0);
  assert.equal(gate.consume(event(30,true,{deltaY:28})),1);
  gate.reset();assert.equal(gate.consume(event(0,true,{deltaY:3,deltaMode:1})),1);
  gate.reset();assert.equal(gate.consume(event(0,true,{deltaY:1,deltaMode:2})),1);
});
test('horizontal, modified, non-edge upward and direction-reversal gestures never advance',()=>{
  for(const extra of [{deltaX:150},{modified:true},{deltaY:-120}]){
    const gate=createReaderWheelGate();assert.equal(gate.consume(event(0,true,extra)),0);
  }
  const gate=createReaderWheelGate();gate.consume(event(0,true,{deltaY:-120}));
  assert.equal(gate.consume(event(100)),0);
});
test('new reader session resets old gesture and leaving bottom cancels eligibility',()=>{
  const gate=createReaderWheelGate();gate.consume(event(0));gate.reset();
  assert.equal(gate.consume(event(10)),1);
  gate.reset();gate.consume(event(0,true,{deltaY:20}));
  assert.equal(gate.consume(event(50,false,{deltaY:20})),0);
  assert.equal(gate.consume(event(80,true,{deltaY:120})),0);
});
test('upward navigation requires a fresh gesture starting at the top',()=>{
  const gate=createReaderWheelGate(),up=(now,atTop)=>event(now,false,{deltaY:-120,atTop});
  assert.equal(gate.consume(up(0,false)),0);
  assert.equal(gate.consume(up(80,true)),0);
  assert.equal(gate.consume(up(500,true)),-1);
});
test('large upward deltas and residual gestures never skip multiple articles',()=>{
  const gate=createReaderWheelGate(),up=now=>event(now,false,{deltaY:-3000,atTop:true});
  assert.equal(gate.consume(up(0)),-1);
  for(const now of [20,100,290,600,700])assert.equal(gate.consume(up(now)),0);
  assert.equal(gate.consume(up(1100)),-1);
});
test('reversing direction within a gesture cannot navigate even on a short article',()=>{
  const gate=createReaderWheelGate();
  assert.equal(gate.consume(event(0,true,{deltaY:20,atTop:true})),0);
  assert.equal(gate.consume(event(40,true,{deltaY:-120,atTop:true})),0);
  assert.equal(gate.consume(event(400,true,{deltaY:-120,atTop:true})),-1);
});
