"use strict";
const assert=require("node:assert/strict");
const {conversationRoute}=require("../extension/routes.js");
assert.equal(conversationRoute("https://chat.google.com/u/0/#chat/dm/abc_123"),"https://chat.google.com/u/0/#chat/dm/abc_123");
assert.equal(conversationRoute("https://chat.google.com/#chat/space/ABC-123"),"https://chat.google.com/#chat/space/ABC-123");
for(const u of ["https://chat.google.com/","https://chat.google.com/#chat/dm/","https://evil.example/#chat/dm/abc","https://chat.google.com.evil.example/#chat/dm/abc","javascript:alert(1)","https://chat.google.com/#chat/dm/abc?x=1","https://chat.google.com@evil.example/#chat/dm/abc"])assert.equal(conversationRoute(u),null);
console.log("Route fixtures PASS");
