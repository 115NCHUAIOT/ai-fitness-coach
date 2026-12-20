# Graph Report - aiFitnessCoach  (2026-12-20)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 3678 nodes · 8433 edges · 177 communities (119 shown, 58 thin omitted)
- Extraction: 91% EXTRACTED · 9% INFERRED · 0% AMBIGUOUS · INFERRED: 717 edges (avg confidence: 0.89)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `fa45d029`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Community 0
- Community 1
- Community 2
- Community 3
- Community 4
- Community 5
- Community 6
- Community 7
- Community 8
- Community 9
- Community 10
- Community 11
- Community 12
- Community 13
- Community 14
- Community 15
- Community 16
- Community 17
- Community 18
- Community 19
- Community 20
- Community 21
- Community 22
- Community 23
- Community 24
- Community 25
- Community 26
- Community 27
- Community 28
- Community 29
- Community 30
- Community 31
- Community 32
- Community 33
- Community 34
- Community 35
- Community 36
- Community 37
- Community 38
- Community 39
- Community 40
- Community 41
- Community 42
- Community 43
- Community 44
- Community 45
- Community 46
- Community 47
- Community 48
- Community 49
- Community 51
- Community 52
- Community 53
- Community 54
- Community 55
- Community 56
- Community 57
- Community 58
- Community 59
- Community 60
- Community 61
- Community 62
- Community 63
- Community 64
- Community 65
- Community 66
- Community 67
- Community 68
- Community 69
- Community 70
- Community 71
- Community 72
- Community 73
- Community 74
- Community 75
- Community 76
- Community 77
- Community 78
- Community 79
- Community 80
- Community 81
- Community 82
- Community 83
- Community 84
- Community 85
- Community 86
- Community 87
- Community 88
- Community 89
- Community 90
- Community 91
- Community 92
- Community 93
- Community 94
- Community 95
- Community 96
- Community 97
- Community 98
- Community 99
- Community 100
- Community 101
- Community 102
- Community 103
- Community 104
- Community 105
- Community 106
- Community 107
- Community 108
- Community 109
- Community 110
- Community 111
- Community 112
- Community 113
- Community 114
- Community 115
- Community 116
- Community 117
- Community 118
- Community 119
- Community 120
- Community 121
- Community 122
- Community 123
- Community 124
- Community 125
- Community 126
- Community 127
- Community 128
- Community 129
- Community 130
- Community 131
- Community 132
- Community 133
- Community 134
- Community 136
- Community 137
- Community 138
- Community 139
- Community 140
- Community 141
- Community 142
- Community 143
- Community 144
- Community 145
- Community 146
- Community 147
- Community 148
- Community 149
- Community 150
- Community 151
- Community 152
- Community 153
- Community 154
- Community 155
- Community 156
- Community 157
- Community 158
- Community 159
- Community 160
- Community 161
- Community 176

## God Nodes (most connected - your core abstractions)
1. `Qwen3TTSHandler` - 66 edges
2. `SpeechStartedEvent` - 57 edges
3. `CancelScope` - 56 edges
4. `RealtimeService` - 53 edges
5. `BaseHandler` - 53 edges
6. `EndOfResponse` - 49 edges
7. `TTSInput` - 47 edges
8. `S2sRealtimeClient` - 45 edges
9. `AssistantTextEvent` - 44 edges
10. `Transcription` - 44 edges

## Surprising Connections (you probably didn't know these)
- `CoachApiTests` --uses--> `Strategy`  [INFERRED]
  tests/testDynamic.py → app/backend/openStreet/services/dynamic.py
- `DynamicTests` --uses--> `LookupProblem`  [INFERRED]
  tests/testDynamic.py → app/backend/openStreet/services/routes.py
- `FacilitySourcesTests` --uses--> `LookupProblem`  [INFERRED]
  tests/testFacilitySources.py → app/backend/openStreet/services/routes.py
- `FoodCaloriesTestCase` --uses--> `CoachToolError`  [INFERRED]
  tests/testFoodCalories.py → app/backend/coach/foodTools.py
- `AuthTests` --uses--> `AuthGate`  [INFERRED]
  tests/testAuth.py → app/backend/main.py

## Import Cycles
- None detected.

## Communities (177 total, 58 thin omitted)

### Community 0 - "Community 0"
Cohesion: 0.04
Nodes (36): Chat, BaseLanguageModelHandler, LanguageModelHandler, StreamContext, VisionLanguageModelHandler, _blockchain_status_question(), _last_user_text(), OpenApiModelHandler (+28 more)

### Community 1 - "Community 1"
Cohesion: 0.03
Nodes (24): MoonshineSTTHandler, benchmark_handler(), BenchmarkResult, load_audio(), main(), print_results(), save_results(), PartialTranscription (+16 more)

### Community 2 - "Community 2"
Cohesion: 0.06
Nodes (13): ParlerTTSHandler, BaseHandler, LMOutputProcessor, EndOfResponse, PipelineMessage, TokenUsage, TTSInput, _make_handler() (+5 more)

### Community 3 - "Community 3"
Cohesion: 0.03
Nodes (93): aboutBtn, aboutClose, aboutModal, account, arcPoint(), audioOutputHint, avatar, buildDirectWsUrl() (+85 more)

### Community 4 - "Community 4"
Cohesion: 0.04
Nodes (40): RealtimeServer, ParlerTTSHandlerArguments, ChatTTSHandlerArguments, FacebookMMSTTSHandlerArguments, FasterWhisperSTTHandlerArguments, KokoroTTSHandlerArguments, LanguageModelHandlerArguments, MeloTTSHandlerArguments (+32 more)

### Community 5 - "Community 5"
Cohesion: 0.06
Nodes (34): call_tool(), confirm(), delete(), delete_confirmed_meal(), detail(), history(), preview(), summary() (+26 more)

### Community 6 - "Community 6"
Cohesion: 0.06
Nodes (25): _audible_stream_chunk(), test_apply_session_voice_override_warns_for_non_file_for_base_model(), test_estimate_max_new_tokens_can_exceed_default_ceiling_when_raised(), test_estimate_max_new_tokens_respects_configured_cap(), test_estimate_max_new_tokens_scales_with_utterance_length(), test_mlx_helper_methods_use_model_config_and_streaming_conversion(), test_prepare_mlx_ref_audio_normalizes_file_and_caches_result(), test_process_custom_voice_passes_non_streaming_mode_to_faster_backend() (+17 more)

### Community 7 - "Community 7"
Cohesion: 0.06
Nodes (19): AssistantTextEvent, PartialTranscriptionEvent, PipelineEvent, TranscriptionCompletedEvent, test_completed_function_calls_have_distinct_retrievable_items(), _pcm_bytes(), _recv(), TestSDKBargeIn (+11 more)

### Community 8 - "Community 8"
Cohesion: 0.05
Nodes (39): api_get_config(), api_get_soul(), api_history_add(), api_put_config(), api_put_soul(), api_test_config(), _authed(), _basic_auth() (+31 more)

### Community 9 - "Community 9"
Cohesion: 0.05
Nodes (10): _apply_update(), RuntimeConfig, runtime_config(), service(), _session_16k(), should_listen(), text_prompt_queue(), _parse_session() (+2 more)

### Community 11 - "Community 11"
Cohesion: 0.05
Nodes (16): CancelScope, get_tts_handler(), demo_smart_progressive(), mp3_tone(), test_cancellation_stops_pending_request(), run(), test_decodes_mp3_to_16khz_pcm(), test_empty_audio_fails() (+8 more)

### Community 12 - "Community 12"
Cohesion: 0.08
Nodes (23): CoachToolError, get_food_analysis_tool(), create_meal(), delete_food_analysis_image(), run_internal_jobs(), connect(), settle_vision_budget(), transaction() (+15 more)

### Community 13 - "Community 13"
Cohesion: 0.09
Nodes (6): SpeechStartedEvent, SpeechStoppedEvent, TokenUsageEvent, TestDispatchPipelineEvent, TestFinishAudioResponse, TestUsageMetricsTracking

### Community 14 - "Community 14"
Cohesion: 0.05
Nodes (50): type, type, type, output_schema, type, type, output_schema, output_schema (+42 more)

### Community 15 - "Community 15"
Cohesion: 0.08
Nodes (9): AudioHandler, RealtimeBaseHandler, ConversationHandler, ConversationItemRetrievedEvent, SessionHandler, ConnState, GlobalUsageMetrics, UsageMetrics (+1 more)

### Community 16 - "Community 16"
Cohesion: 0.11
Nodes (30): FoodProblem, FoodRoute, handle(), get_food_analysis(), get_meal(), list_meals(), _load_analysis_detail(), _load_meal_out() (+22 more)

### Community 18 - "Community 18"
Cohesion: 0.06
Nodes (6): _pcm_bytes(), test_calls_reports_missing_webrtc_extra(), TestCleanup, TestClientEventDispatch, TestConnection, TestSendLoop

### Community 19 - "Community 19"
Cohesion: 0.12
Nodes (24): _code_ttl(), _config(), _connect(), _db_path(), _email(), EmailInput, _hash(), init_auth_db() (+16 more)

### Community 20 - "Community 20"
Cohesion: 0.09
Nodes (13): test_model_path_from_faster_whisper(), test_model_path_override_and_missing(), test_streaming_state_context_and_reset(), _FakeVADModel, _finish_utterance(), test_brief_silence_is_preserved_when_speech_resumes(), test_final_samples_are_kept_until_vad_declares_done(), test_pre_speech_padding_is_prepended_to_final_utterance() (+5 more)

### Community 21 - "Community 21"
Cohesion: 0.07
Nodes (39): input_schema, owner_module, read_only, input_schema, owner_module, read_only, description, input_schema (+31 more)

### Community 22 - "Community 22"
Cohesion: 0.06
Nodes (8): RealtimeService, _free_port(), server_env(), _ServerEnv, TestHandleAudioCommit, TestHandleResponseCancel, TestMakeError, setup()

### Community 23 - "Community 23"
Cohesion: 0.08
Nodes (20): agents_sdk_bundle(), _authed(), avatar_health(), avatar_idle(), config(), diag(), fitness_panel_script(), fitness_panel_styles() (+12 more)

### Community 24 - "Community 24"
Cohesion: 0.09
Nodes (6): AuthGate, seed_auth_session(), whitelist_file(), AssistantIntegrationTests, AuthTests, meteo_fixture()

### Community 25 - "Community 25"
Cohesion: 0.10
Nodes (17): attach(), _client_ip(), current_access_token(), current_oauth(), current_user(), _field(), oauth_login_required_reason(), _oauth_token() (+9 more)

### Community 26 - "Community 26"
Cohesion: 0.11
Nodes (3): codedError(), S2sRealtimeClient, sdk()

### Community 27 - "Community 27"
Cohesion: 0.10
Nodes (4): test_function_call_output_receives_id_and_follows_call(), TestConversationItemRetrieve, TestHandleConversationItemCreate, TestHandleResponseCreate

### Community 28 - "Community 28"
Cohesion: 0.09
Nodes (17): _bounded_body(), create_frontend_app(), client(), forward(), login(), login_page(), map_page(), proxy() (+9 more)

### Community 29 - "Community 29"
Cohesion: 0.16
Nodes (34): createAnalysis(), createMeal(), declareUpload(), deleteAnalysisImage(), deleteMeal(), getAnalysis(), getMe(), listFoodReference() (+26 more)

### Community 30 - "Community 30"
Cohesion: 0.06
Nodes (35): pattern, type, type, format, type, format, type, properties (+27 more)

### Community 31 - "Community 31"
Cohesion: 0.10
Nodes (7): generate_image_ref_and_key(), get_storage_adapter(), LocalStorageAdapter, StorageAdapter, StorageError, SupabaseStorageAdapter, validate_declared_upload()

### Community 32 - "Community 32"
Cohesion: 0.14
Nodes (13): _detect_face_box(), frames_of(), report(), composite(), eye_alpha(), face_box(), main(), read_frames() (+5 more)

### Community 33 - "Community 33"
Cohesion: 0.11
Nodes (16): require_lipsync_module(), _ensure_idle(), _ensure_idle_locked(), _free_cuda_cache(), health(), idle(), _image_size(), lipsync() (+8 more)

### Community 34 - "Community 34"
Cohesion: 0.11
Nodes (18): route_detail(), weather(), clean(), fetch_forecast(), local_time(), parse_cwa(), parse_meteo(), Area (+10 more)

### Community 35 - "Community 35"
Cohesion: 0.12
Nodes (16): preview_run(), call_outdoor(), choose_strategy(), plan_run(), Result, route_at_position(), preview(), plan_pedestrian_route() (+8 more)

### Community 36 - "Community 36"
Cohesion: 0.09
Nodes (9): WebSocketStreamer, ControlKind, is_control_message(), PipelineControlMessage, EchoHandler, FakeWebSocket, test_base_handler_session_end_resets_without_stopping(), test_websocket_send_loop_ignores_session_end_until_stop() (+1 more)

### Community 37 - "Community 37"
Cohesion: 0.10
Nodes (17): _add(), begin(), budget_for(), _connect(), end(), hash_key(), heartbeat(), init() (+9 more)

### Community 38 - "Community 38"
Cohesion: 0.09
Nodes (17): _cached(), _geoapify_elements(), geoapify_facilities(), fetch(), overpass_facilities(), government_toilets(), _load(), _bounds() (+9 more)

### Community 39 - "Community 39"
Cohesion: 0.14
Nodes (16): AuthProblem, create_session_cookie_value(), _demo_enabled(), get_current_user(), login(), logout(), me(), parse_session_cookie_value() (+8 more)

### Community 41 - "Community 41"
Cohesion: 0.13
Nodes (29): supportsLocalPosition(), areaAt(), locate(), query(), showDevice(), showRouteFacilities(), area, cancelPlanning() (+21 more)

### Community 42 - "Community 42"
Cohesion: 0.11
Nodes (4): wav_bytes(), Wav2LipTests, Wav2LipWarmupValidationTests, wav_bytes()

### Community 43 - "Community 43"
Cohesion: 0.14
Nodes (21): Areas, CoordinateWeather, ErrorResult, facilities_at_position(), Facility, forecast_at_position(), list_areas(), NearbyFacilities (+13 more)

### Community 44 - "Community 44"
Cohesion: 0.16
Nodes (7): avatarImageUrl(), AvatarView, loadCharacterPresets(), renderAvatarStrip(), saveSettings(), selectCharacter(), syncAvatarStrip()

### Community 45 - "Community 45"
Cohesion: 0.13
Nodes (14): _resolve_text_llm_config(), _text_fallback_ready(), text_reply(), generate(), ExpressionParser, stream_segments(), produce(), run() (+6 more)

### Community 46 - "Community 46"
Cohesion: 0.10
Nodes (7): outdoor_token_dependency(), verify(), OutdoorRoute, create_outdoor_app(), LookupProblem, CoachApiTests, OutdoorToolContractTests

### Community 48 - "Community 48"
Cohesion: 0.09
Nodes (4): KokoroTTSHandler, acquire_mlx_lock(), MLXLockContext, release_mlx_lock()

### Community 49 - "Community 49"
Cohesion: 0.11
Nodes (14): calls(), _lb_leave(), livetalking_audio(), livetalking_interrupt(), livetalking_offer(), _livetalking_post(), _load_balancer_headers(), queue_end() (+6 more)

### Community 51 - "Community 51"
Cohesion: 0.14
Nodes (13): main(), literal(), load(), main(), Product, to_sql(), import_national(), main() (+5 more)

### Community 52 - "Community 52"
Cohesion: 0.08
Nodes (13): devDependencies, @playwright/test@1.62.1, avatarCalls, errors, chips, marks, args, marks (+5 more)

### Community 53 - "Community 53"
Cohesion: 0.08
Nodes (4): a(), Ci(), l(), x()

### Community 54 - "Community 54"
Cohesion: 0.17
Nodes (12): create_food_analysis(), declare_food_upload(), retry_food_analysis(), BudgetExceededError, get_idempotent_response(), IdempotencyConflictError, parse_utc(), request_digest() (+4 more)

### Community 55 - "Community 55"
Cohesion: 0.11
Nodes (3): OutputTrack, PeerSocket, calls_endpoint()

### Community 56 - "Community 56"
Cohesion: 0.16
Nodes (8): benchmark_handler(), BenchmarkResult, build_benchmark_targets(), main(), normalize_qwen3_mlx_quantizations(), print_results(), save_results(), FacebookMMSTTSHandler

### Community 58 - "Community 58"
Cohesion: 0.13
Nodes (9): elevation_profile(), _validated(), get_open_meteo(), corridor_distance(), route_facilities(), enrich_candidates(), facilities(), sample_path() (+1 more)

### Community 59 - "Community 59"
Cohesion: 0.10
Nodes (3): healthz(), map_page(), DeviceLocation

### Community 60 - "Community 60"
Cohesion: 0.10
Nodes (21): dependencies, hono@4.13.0, @openai/agents@0.14.3, zod@4.4.3, engines, node, name, private (+13 more)

### Community 61 - "Community 61"
Cohesion: 0.16
Nodes (21): acquireMicStream(), createResumedAudioContext(), doStart(), endQueueTicket(), endTrackedSession(), handleStartError(), micConstraints(), onClientStatus() (+13 more)

### Community 62 - "Community 62"
Cohesion: 0.19
Nodes (16): validFix(), createGpsDistanceTracker(), append(), reset(), snapshot(), start(), stop(), gpsDistanceMeters() (+8 more)

### Community 64 - "Community 64"
Cohesion: 0.13
Nodes (20): items, type, items, properties, required, type, items, type (+12 more)

### Community 65 - "Community 65"
Cohesion: 0.20
Nodes (11): create_app(), clean_session(), _flush_queue(), lifespan(), realtime_endpoint(), _send_loop(), _to_audio_bytes(), _keep_audio_sentinel() (+3 more)

### Community 66 - "Community 66"
Cohesion: 0.15
Nodes (5): FunctionTool, _dedupe_types(), build_block_regex(), build_tool_system_prompt(), TestToolToCodePrompt

### Community 67 - "Community 67"
Cohesion: 0.15
Nodes (10): _finalize_grant(), _log_load_balancer_failure(), _login_required_response(), me(), queue_status(), _safe_json(), session(), _startup() (+2 more)

### Community 68 - "Community 68"
Cohesion: 0.14
Nodes (5): post(), SDK_CONFIG, startTestServer(), state(), waitFor()

### Community 69 - "Community 69"
Cohesion: 0.15
Nodes (5): parse_function_call(), TestMultiLineParsing, TestNestedParens, TestParseFunctionCall, TestPositionalArguments

### Community 70 - "Community 70"
Cohesion: 0.13
Nodes (3): bindPortraitPointer(), PortraitReaction, Context

### Community 71 - "Community 71"
Cohesion: 0.17
Nodes (5): _b64_pcm(), _make_audio_append(), _pcm_bytes(), TestEncodeAudioChunk, TestHandleAudioAppend

### Community 72 - "Community 72"
Cohesion: 0.14
Nodes (9): DEFAULT_OPTIONS, splitPcmAtLowEnergy(), extractResponseTranscript(), trimTrailingSlash(), VIS_BAND_EDGES, VIS_FFT_SIZE, AUDIO_SAMPLE_RATE, AUDIO_WORKLET_VERSION (+1 more)

### Community 73 - "Community 73"
Cohesion: 0.16
Nodes (14): canvas, clearPin(), confirmPin, drawGpsTrack(), drawMap(), endPicking(), fallback, fit (+6 more)

### Community 74 - "Community 74"
Cohesion: 0.16
Nodes (9): assert_no_horizontal_overflow(), run_pc_and_mobile(), check_browser(), check_facilities(), check_gps_distance_measurement(), check_module_reuse(), check_route_preview(), snapshot() (+1 more)

### Community 75 - "Community 75"
Cohesion: 0.21
Nodes (6): Account, fmt(), $, DEBUG, escHtml(), truncateError()

### Community 76 - "Community 76"
Cohesion: 0.17
Nodes (12): blockchainInstructions, blockchainTool, executeBlockchainTool(), fetchBlockchainPublicSummary(), timestamp(), fakeSdk, invoke(), now (+4 more)

### Community 77 - "Community 77"
Cohesion: 0.24
Nodes (10): inCampusArea(), searchNearby(), planRoute(), routeCandidates(), weatherAtPosition(), facilityIcon(), facilityPaths, facilityTitle() (+2 more)

### Community 78 - "Community 78"
Cohesion: 0.16
Nodes (5): _extract_function_name(), _literal_from_ast(), _parse_call_expr(), parse_multiple_functions(), _split_top_level_calls()

### Community 81 - "Community 81"
Cohesion: 0.24
Nodes (10): barge_in(), connection(), finish_response(), sdk_bundle(), sdk_page(), settle_audio(), start_audio(), state() (+2 more)

### Community 82 - "Community 82"
Cohesion: 0.16
Nodes (6): avatar_lipsync(), search(), SearchRequest, test_web_server_serves_public_frontend_and_character_portraits(), AvatarLipsyncUploadLimitTest, StreamingRequest

### Community 84 - "Community 84"
Cohesion: 0.19
Nodes (9): _build_session_update(), listen_and_play_realtime(), clear_live_user_text(), clear_playback_buffer(), receive_events(), render_live_user_text(), ListenAndPlayRealtimeArguments, main() (+1 more)

### Community 87 - "Community 87"
Cohesion: 0.14
Nodes (14): type, has_missing_nutrients, total_carbs_g, total_fat_g, total_kcal, total_protein_g, totals, type (+6 more)

### Community 88 - "Community 88"
Cohesion: 0.19
Nodes (6): delete_meal(), receive_local_signed_upload(), delete_meal_from_nutrition(), _nutrition_config(), sync_meal_to_nutrition(), SyncOutcome

### Community 89 - "Community 89"
Cohesion: 0.14
Nodes (13): context, dockerfile, resources, build, command, deploy, expose, ports (+5 more)

### Community 90 - "Community 90"
Cohesion: 0.32
Nodes (3): FunctionToolCall, _make_tool(), TestToRealtimeToolCall

### Community 91 - "Community 91"
Cohesion: 0.25
Nodes (3): apply_provider_environment(), provider_extra_body(), DeepSeekProviderConfigTests

### Community 92 - "Community 92"
Cohesion: 0.20
Nodes (3): apply_config(), load_config(), PrivateConfigTests

### Community 93 - "Community 93"
Cohesion: 0.14
Nodes (10): LLM_BASE_URL, LLM_MODEL, OPENAI_API_KEY, loadEnv.sh script, runAvatar.sh script, S2S_LLM_PROVIDER, runS2sDeepseek.sh script, HF_HOME (+2 more)

### Community 94 - "Community 94"
Cohesion: 0.21
Nodes (6): health_live(), health_ready(), lifespan(), root_redirect(), db_path(), initialize_food_db()

### Community 97 - "Community 97"
Cohesion: 0.24
Nodes (5): createVisemePreview(), createVisemeTimeline(), visemeAt(), VISEMES, Audio

### Community 98 - "Community 98"
Cohesion: 0.27
Nodes (5): _concat(), pcm16ToWavBlob(), SentAudioRecorder, USER_AUDIO_SAMPLE_RATE, _writeAscii()

### Community 99 - "Community 99"
Cohesion: 0.22
Nodes (10): createRunningMap(), clearFacilities(), clearPin(), clearPosition(), clearRoute(), drawRoute(), fitRoute(), setPin() (+2 more)

### Community 100 - "Community 100"
Cohesion: 0.17
Nodes (12): additionalProperties, properties, required, type, avoid, budget_twd, diet, distance_km (+4 more)

### Community 104 - "Community 104"
Cohesion: 0.18
Nodes (12): Ae(), be(), h(), Ie(), Jt(), ke(), Le(), O() (+4 more)

### Community 105 - "Community 105"
Cohesion: 0.18
Nodes (11): type, const, type, properties, analysis_id, card_type, is_demo, source (+3 more)

### Community 106 - "Community 106"
Cohesion: 0.18
Nodes (11): type, type, properties, type, type, grams, is_missing_nutrition, kcal (+3 more)

### Community 107 - "Community 107"
Cohesion: 0.35
Nodes (6): analyze_food_image(), _run_gemini_vision(), _run_mock_vision(), VisionCandidateItem, VisionProviderError, VisionResult

### Community 108 - "Community 108"
Cohesion: 0.29
Nodes (3): LipSyncEngine, _read_wav(), _validate_livetalking_repo()

### Community 110 - "Community 110"
Cohesion: 0.27
Nodes (5): available(), capability(), Fix, once(), read_device()

### Community 111 - "Community 111"
Cohesion: 0.22
Nodes (11): activeToolDefs(), autoStartCamera(), disableCamera(), enableCamera(), fetchConfig(), pushToolsToSession(), saveTools(), searchAvailable() (+3 more)

### Community 114 - "Community 114"
Cohesion: 0.27
Nodes (10): c(), e(), hi(), m(), q(), Qe(), ve(), xe() (+2 more)

### Community 115 - "Community 115"
Cohesion: 0.22
Nodes (10): De(), ei(), ii(), Je(), ni(), oi(), p(), pe() (+2 more)

### Community 116 - "Community 116"
Cohesion: 0.22
Nodes (9): has_missing_nutrients, total_carbs_g, total_fat_g, total_kcal, total_protein_g, totals, properties, required (+1 more)

### Community 117 - "Community 117"
Cohesion: 0.28
Nodes (3): InvalidImageError, SanitizedImage, validate_and_strip_exif()

### Community 118 - "Community 118"
Cohesion: 0.22
Nodes (6): locationRetry, locationStatus, mapContainer, mapFrame, mapToggle, panel

### Community 120 - "Community 120"
Cohesion: 0.28
Nodes (9): F(), G(), j(), k(), me(), Oe(), s(), Se() (+1 more)

### Community 121 - "Community 121"
Cohesion: 0.29
Nodes (8): items, type, enum, items, required, type, actions, items

### Community 123 - "Community 123"
Cohesion: 0.29
Nodes (3): LiveTalkingProxyTest, client_factory(), upstream()

### Community 124 - "Community 124"
Cohesion: 0.32
Nodes (3): _condition(), met_norway_weather(), _series()

### Community 126 - "Community 126"
Cohesion: 0.29
Nodes (6): additionalProperties, required, $schema, schema_version, title, type

### Community 128 - "Community 128"
Cohesion: 0.33
Nodes (3): WebRTCCallsProxyTest, client_factory(), upstream()

### Community 133 - "Community 133"
Cohesion: 0.67
Nodes (6): createLocationTracker(), begin(), getOnce(), startTracking(), stopTracking(), supported()

### Community 134 - "Community 134"
Cohesion: 0.33
Nodes (6): at(), d(), ht(), Li(), v(), W()

### Community 136 - "Community 136"
Cohesion: 0.40
Nodes (4): description, $schema, schema_version, title

### Community 137 - "Community 137"
Cohesion: 0.50
Nodes (5): i(), Mi(), ne(), e(), zi()

### Community 138 - "Community 138"
Cohesion: 0.50
Nodes (4): default, enum, type, intensity

### Community 139 - "Community 139"
Cohesion: 0.50
Nodes (4): maximum, minimum, type, lon

### Community 140 - "Community 140"
Cohesion: 0.50
Nodes (4): target_duration_s, maximum, minimum, type

### Community 141 - "Community 141"
Cohesion: 0.50
Nodes (4): bi(), Pi(), Ti(), u()

### Community 142 - "Community 142"
Cohesion: 0.50
Nodes (3): setupLivetalking.sh script, UV_CONCURRENT_DOWNLOADS, UV_HTTP_TIMEOUT

### Community 143 - "Community 143"
Cohesion: 0.67
Nodes (3): status, enum, type

### Community 144 - "Community 144"
Cohesion: 0.67
Nodes (3): retrieved_at, format, type

### Community 145 - "Community 145"
Cohesion: 0.67
Nodes (3): status, enum, type

### Community 146 - "Community 146"
Cohesion: 0.67
Nodes (3): valid_at, format, type

### Community 147 - "Community 147"
Cohesion: 0.67
Nodes (3): weekly_completed_runs, minimum, type

## Knowledge Gaps
- **14 isolated node(s):** `speech-to-speech`, `HF_HOME`, `LLM_BASE_URL`, `LLM_MODEL`, `OPENAI_API_KEY` (+9 more)
  These have ≤1 connection - possible missing edges. (Counts symbols only; 1288 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **58 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `RealtimeService` connect `Community 22` to `Community 0`, `Community 4`, `Community 7`, `Community 9`, `Community 11`, `Community 13`, `Community 15`, `Community 18`, `Community 27`, `Community 65`, `Community 71`, `Community 81`, `Community 83`, `Community 95`, `Community 101`?**
  _High betweenness centrality (0.029) - this node is a cross-community bridge._
- **Are the 26 inferred relationships involving `Qwen3TTSHandler` (e.g. with `test_apply_session_voice_override_warns_for_non_file_for_base_model()` and `test_estimate_max_new_tokens_can_exceed_default_ceiling_when_raised()`) actually correct?**
  _`Qwen3TTSHandler` has 26 INFERRED edges - model-reasoned connections that need verification._
- **What connects `speech-to-speech`, `HF_HOME`, `LLM_BASE_URL` to the rest of the system?**
  _14 weakly-connected nodes found - possible missing edges._
- **Should `Community 0` be split into smaller, more focused modules?**
  _Cohesion score 0.0364449261617667 - nodes in this community are weakly interconnected._
- **Why does `CancelScope` connect `Community 11` to `Community 0`, `Community 2`, `Community 4`, `Community 6`, `Community 7`, `Community 18`, `Community 22`, `Community 48`, `Community 56`, `Community 65`, `Community 81`?**
  _High betweenness centrality (0.020) - this node is a cross-community bridge._
- **Are the 13 inferred relationships involving `SpeechStartedEvent` (e.g. with `AudioHandler` and `RealtimeService`) actually correct?**
  _`SpeechStartedEvent` has 13 INFERRED edges - model-reasoned connections that need verification._
- **Should `Community 1` be split into smaller, more focused modules?**
  _Cohesion score 0.03425742574257426 - nodes in this community are weakly interconnected._