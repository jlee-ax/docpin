# README visual examples

<p align="center"><a href="../README.md">DocPin</a> · <strong>English</strong> · <a href="SCREENSHOTS.ko.md" lang="ko">한국어</a> · <a href="SCREENSHOTS.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="SCREENSHOTS.ja.md" lang="ja">日本語</a></p>

The workspace illustration, overview animation and static examples described below use authored data. The [evaluation screenshots](../README.md#evaluation) document separate, recorded runs.

## Animated overview

The hero animation is an edited product reconstruction, not a screen recording
of a live model run or a response-time benchmark. It combines authored interface
states, public-paper excerpts and rendered water/knowledge-graph scenes.

The silent AVIF delivery file is 1600 × 1500, with all 1,729 frames at 30 fps
(57.633 seconds). It repeats automatically without a playback limit and contains
no audio track. The READMEs show a static workspace image when reduced motion is requested or the browser does not support AVIF.

## Static interface examples

- **Research workspace:** the released PDF.js reader and chat renderer display an
  original, authored note about gradient descent and an authored example answer.
- **Citation preview:** the released citation and mathematics renderer displays an
  authored source excerpt. Desktop and narrow versions use the same content.
- **Research History:** the released graph and inspector display an authored
  twelve-node example linking gradient descent, momentum and smoothness notes.
  Node labels, relationships and references are illustrative, not generated
  research. The interface's provenance labels describe the UI state being shown,
  not a review conducted for these screenshots.

The captures use the v0.1.21 rendering code and styles, with a screenshot-only
bootstrap supplying example state instead of production API responses. The image
data does not enter the distributed app. Light and dark versions use the app's
themes. The examples contain no private PDFs, account data, real conversations
or authentication details.

No live model calls, production-server requests or cloud resources were used to
create these images. For actual test coverage, see [Validation](VALIDATION.md).

## Evidence method diagram

The [Evidence diagram](images/evidence-method.svg) describes the managed Evidence
implementation in the distributed app. Its upper region is the reviewed-output
execution path; the lower region expands that path's source-use qualification
operation. The regions share one scale and are published as one image. Their
labels, source relationships and review conditions are preserved from the
separately reviewed technical figures.

The PNG is an inline preview of the SVG. The diagram is an architectural
description, not a recorded run, benchmark result or proof of model correctness.
Warning-marked unreviewed outputs, source-extract fallbacks and failure exits are
outside the depicted reviewed-output path.
