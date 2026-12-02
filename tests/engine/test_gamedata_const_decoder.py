import flatbuffers
import pytest

from arknights_unpacker.extraction.decoder import decode_table_bytes, schema


def _signed_const_table(inserted_slot):
    generated = schema('gamedata_const')
    builder = flatbuffers.Builder()
    version = builder.CreateString('80.0.0')
    marker = builder.CreateString('communication_channel') if inserted_slot else None
    term = builder.CreateString('ba.test_effect')
    name = builder.CreateString('测试效果')
    description = builder.CreateString('来自同一常量表的术语释义')
    generated.clz_Torappu_TermDescriptionDataStart(builder)
    generated.clz_Torappu_TermDescriptionDataAddTermId(builder, term)
    generated.clz_Torappu_TermDescriptionDataAddTermName(builder, name)
    generated.clz_Torappu_TermDescriptionDataAddDescription(builder, description)
    entry = generated.clz_Torappu_TermDescriptionDataEnd(builder)
    generated.dict__string__clz_Torappu_TermDescriptionDataStart(builder)
    generated.dict__string__clz_Torappu_TermDescriptionDataAddKey(builder, term)
    generated.dict__string__clz_Torappu_TermDescriptionDataAddValue(builder, entry)
    entry = generated.dict__string__clz_Torappu_TermDescriptionDataEnd(builder)
    generated.clz_Torappu_GameDataConstsStartTermDescriptionDictVector(builder, 1)
    builder.PrependUOffsetTRelative(entry)
    terms = builder.EndVector()

    generated.clz_Torappu_GameDataConsts_AVGReaderModeDefaultSettingStart(builder)
    generated.clz_Torappu_GameDataConsts_AVGReaderModeDefaultSettingAddDefaultReaderFontsize(builder, 24)
    reader = generated.clz_Torappu_GameDataConsts_AVGReaderModeDefaultSettingEnd(builder)

    shift = int(inserted_slot)
    builder.StartObject(125 + shift)
    generated.clz_Torappu_GameDataConstsAddTermDescriptionDict(builder, terms)
    generated.clz_Torappu_GameDataConstsAddDataVersion(builder, version)
    if inserted_slot:
        builder.PrependUOffsetTRelativeSlot(110, marker, 0)
    builder.PrependInt32Slot(110 + shift, 1, 0)
    builder.PrependInt32Slot(111 + shift, 10, 0)
    builder.PrependBoolSlot(112 + shift, True, False)
    builder.PrependBoolSlot(123 + shift, True, False)
    builder.PrependUOffsetTRelativeSlot(124 + shift, reader, 0)
    builder.Finish(builder.EndObject())
    return bytes(128) + bytes(builder.Output())


@pytest.mark.parametrize('inserted_slot', [False, True], ids=['pinned', 'pc-shifted'])
def test_const_reader_recovers_terms_and_fields_after_pc_insertion(inserted_slot):
    data, evidence = decode_table_bytes(_signed_const_table(inserted_slot), 'gamedata_const')

    assert data['dataVersion'] == '80.0.0'
    assert data['termDescriptionDict']['ba.test_effect']['termName'] == '测试效果'
    assert (data['defaultMinMultipleBattleTimes'], data['defaultMaxMultipleBattleTimes']) == (1, 10)
    assert data['multipleActionOpen'] is True
    assert data['isSoCharEnabled'] is True
    assert data['avgReaderModeDefaultSetting']['defaultReaderFontsize'] == 24
    if inserted_slot:
        assert 224 in evidence['fields']['$schemaProfile']['unknownPcRootSlots']
    else:
        assert '$schemaProfile' not in evidence['fields']
