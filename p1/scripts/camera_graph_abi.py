"""Verify the dedicated 20F66 graph diagnostic against local symbols and original text."""
import hashlib,struct,re
from camera_abi import read,T,TEXT,symbol_table,stub
from snapshot import check
from pack_ram import S
METHODS={
 'BWQuickTimeMovieFileSinkNode renderSampleBuffer:forInput:':0x1a1fe75e8,
 'BWAudioConverterNode renderSampleBuffer:forInput:':0x1a202cfe0,
 'BWVideoOrientationMetadataNode renderSampleBuffer:forInput:':0x1a215c930,
 'BWGraph stop:':0x1a1f1fb24, 'BWAudioSourceNode stop:':0x1a1f4dc70,
 'BWNodeOutput markEndOfLiveOutput':0x1a1f1b6cc,'BWQuickTimeMovieFileSinkNode didReachEndOfDataForInput:':0x1a1f46ef4,
 'BWNodeInput(LegacyMediaConfigurationAndProperties) liveFormat':0x1a1f4e950,
 'BWNodeOutput(LegacyMediaConfigurationAndProperties) liveFormat':0x1a1eddec8,
 'BWSinkNode isActive':0x1a202d924}
VIDEO_METHODS={'BWVideoCompressorNode renderSampleBuffer:forInput:':0x1a20edb8c,
               'BWLimitedGMErrorLogger logErrorNumber:errorString:':0x1a2014cb8}
SITES={0x1a213a458:'liveFormat',0x1a213a470:'liveFormat',0x1a213a658:'liveFormat',
       0x1a213a69c:'liveFormat',0x1a213ac24:'liveFormat',0x1a213ab90:'isActive'}
def verify():
    code=read('09',0x1a1e98f70,0x2f7584)
    check(hashlib.sha256(code).hexdigest()==TEXT,'different CMCapture')
    cm=T/'symbolicated/System/Library/PrivateFrameworks/CMCapture.framework/CMCapture'
    tab=symbol_table(cm)
    clock='_OBJC_IVAR_$_BWAudioSourceNode._silenceFramesFillingDisabled'
    check(tab[clock]==0x1dd72ac0c and struct.unpack('<I',read('27.dylddata',tab[clock],4))==(584,) and
          tab['_asn_audioUnitRenderProc']==0x1a1ea089c and tab['-[BWAudioSourceNode start:]']==0x1a1eefa18 and
          tab['_OBJC_IVAR_$_BWAudioSourceNode._nextExpectedHostTime']==0x1dd72abe4 and
          tab['-[BWAudioSourceNode _createSampleBufferForTimestampedAudioBufferList:audioBufferIndex:]']==0x1a1ecdb90,
          'different source clock ABI')
    audio=symbol_table(T/'symbolicated/System/Library/Frameworks/CoreAudio.framework/CoreAudio')
    check(stub(0x1a258bccc)==audio['_AudioConvertHostTimeToNanos'] and
          stub(0x1a258bcd8)==audio['_AudioConvertNanosToHostTime'] and
          all(read('09',a,4).hex()==op for a,op in [
              (0x1a1ea09ac,'200108cb'),(0x1a1ea0aa4,'e9050035'),(0x1a1ea0b3c,'e83a00b9'),
              (0x1a1ea0e18,'686a29f8'),(0x1a211f830,'9f6a2938'),(0x1a1ecdc78,'ddff1a94')]),
          'unexpected timestamp or audio padding code')
    src=(S/'userland/src/inject_media.c').read_text()
    vt=symbol_table(T/'symbolicated/System/Library/Frameworks/VideoToolbox.framework/VideoToolbox')
    check(stub(0x1a258d958)==vt['_VTCompressionSessionCreate'] and
          stub(0x1a258da30)==vt['_VTSessionCopySupportedPropertyDictionary'],'different video compressor imports')
    for field,offset in [('_compressionSettings',96),('_compressionSession',120),('_didPrepareToEncode',136),
                         ('_encodedFirstVideoBuffer',193),('_emittedFirstVideoBuffer',194)]:
        addr=tab['_OBJC_IVAR_$_BWVideoCompressorNode.'+field]
        check(struct.unpack('<I',read('27.dylddata',addr,4))==(offset,),'different compressor layout '+field)
    for addr,key in [(0x1d7bbd1a0,'Codec'),(0x1d7bb8b60,'Width'),(0x1d7bb8b80,'Height'),
                     (0x1d7bce2a0,'EncoderSpecification'),(0x1d7bb8bc0,'CompressionProperties')]:
        p=read('27.dylddata',addr+16,8,True)
        check(read('09',p,48).split(b'\0')[0]==('AVVideo'+key+'Key').encode(),'different compressor setting')
    for method,addr in {**METHODS,**VIDEO_METHODS}.items():
        ref=method.split()[0].split('(')[0]
        check(tab['-['+method+']']==addr and
              ('{ "'+ref+'", "'+method.split()[1]+'", '+hex(addr)+'UL,') in src,'moved '+method)
    seen={}
    with (T/'CMCapture.s').open() as f:
        for line in f:
            if not line.startswith('00000001a213a'):continue
            pc=int(line[:16],16)
            if pc in SITES:
                check('bl\t_objc_msgSend$'+SITES[pc] in line,'different graph lookup')
                seen[pc]=SITES[pc]
    check(seen==SITES and all(struct.unpack('<I',read('09',a,4))[0]>>26==37 for a in SITES),
          'missing graph timeout branch')
    check(read('09',0x1a1f1fe60,4)==struct.pack('<I',0xd4200020) and
          tab['-[BWGraph _logActiveNodesAfterGraphStopTimeout]']==0x1a213a34c and
          tab['-[BWGraph _logActiveSinkNodesAfterGraphStopTimeout]']==0x1a213a9f0,'different stop timeout')
    return len(METHODS)+len(VIDEO_METHODS),len(seen)
if __name__=='__main__':print('20F66 media graph methods, timeout sites',verify())
