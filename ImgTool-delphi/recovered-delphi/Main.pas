unit Main;

interface

uses
  Winapi.Windows, System.SysUtils, System.Classes, System.Types,
  Vcl.Graphics, Vcl.Controls, Vcl.Forms, Vcl.Dialogs, Vcl.StdCtrls,
  Vcl.ExtCtrls, Vcl.Buttons, Vcl.ComCtrls, Vcl.FileCtrl, Vcl.Samples.Spin, ImageCore;

type
  TInteractionMode = (imNone, imCrop, imEraser, imPickBlack, imPickWhite);
  TLegacyAdjData = array[0..55] of Byte;

  TFormMain = class(TForm)
    PanelImg: TScrollBox;
    PanelPaper: TScrollBox;
    Image: TPaintBox;
    TimerFileList: TTimer;
    OdOpenFIle: TOpenDialog;
    Bevel1: TBevel;
    BtOpenFile: TSpeedButton;
    LbX: TLabel;
    LbY: TLabel;
    LbTimer: TLabel;
    Panel1: TPanel;
    LbPrinter: TLabel;
    LbPaper: TLabel;
    LbCopies: TLabel;
    BtSave: TButton;
    BtDispOri: TButton;
    BtPrint: TButton;
    CbPrintSelect: TComboBox;
    BtExit: TButton;
    CbPaperList: TComboBox;
    SeCopies: TSpinEdit;
    BtAbout: TButton;
    Panel4: TPanel;
    Label6: TLabel;
    CbKeepAspect: TCheckBox;
    CbCustomPaper: TCheckBox;
    RdA4: TRadioButton;
    Rd8K: TRadioButton;
    BtLayout: TButton;
    CbLandscape: TCheckBox;
    EdPaperHeight: TEdit;
    EdPaperWidth: TEdit;
    EtImgName: TEdit;
    Panel5: TPanel;
    Label5: TLabel;
    LbSigma: TLabel;
    Label9: TLabel;
    LbWt: TLabel;
    Label12: TLabel;
    LbBk: TLabel;
    CbDefAdj: TCheckBox;
    TbrWt: TTrackBar;
    TbrBk: TTrackBar;
    TbrSigma: TTrackBar;
    Panel9: TPanel;
    PanelLevel: TPanel;
    ThumbLow: TImage;
    ThumbMid: TImage;
    ThumbHi: TImage;
    Bevel2: TBevel;
    BtPipetBk: TSpeedButton;
    Bevel3: TBevel;
    CbLevelChannel: TComboBox;
    BtLevCancel: TButton;
    BtPipetWt: TSpeedButton;
    CbDeEdge: TCheckBox;
    LbLevelBk: TLabel;
    LbLevelWt: TLabel;
    CbAutoDeSkew: TCheckBox;
    RadioGroup1: TRadioGroup;
    Rd0: TRadioButton;
    Rd90: TRadioButton;
    Rd180: TRadioButton;
    Rd270: TRadioButton;
    CbGray: TCheckBox;
    Label1: TLabel;
    LbWidth: TLabel;
    Label3: TLabel;
    LbHeight: TLabel;
    Label2: TLabel;
    Label4: TLabel;
    CbCleanA: TCheckBox;
    EdAngle: TEdit;
    Panel2: TPanel;
    BtEraser: TBitBtn;
    BtCutImg: TBitBtn;
    EdEraserSize: TSpinEdit;
    CbLoadCfg: TCheckBox;
    BtSaveCfg: TButton;
    FileListBox: TFileListBox;
    ImgLevelGraph: TPaintBox;
    CbNegative: TCheckBox;
    procedure BtOpenDirClick(Sender: TObject);
    procedure FormCreate(Sender: TObject);
    procedure FormClose(Sender: TObject; var Action: TCloseAction);
    procedure FormResize(Sender: TObject);
    procedure FormKeyDown(Sender: TObject; var Key: Word; Shift: TShiftState);
    procedure FormMouseEnter(Sender: TObject);
    procedure FormMouseWheelDown(Sender: TObject; Shift: TShiftState; MousePos: TPoint; var Handled: Boolean);
    procedure FormMouseWheelUp(Sender: TObject; Shift: TShiftState; MousePos: TPoint; var Handled: Boolean);
    procedure ImageMouseMove(Sender: TObject; Shift: TShiftState; X, Y: Integer);
    procedure ImageMouseDown(Sender: TObject; Button: TMouseButton; Shift: TShiftState; X, Y: Integer);
    procedure TbrWtChange(Sender: TObject);
    procedure BtDispOriClick(Sender: TObject);
    procedure CbDefAdjClick(Sender: TObject);
    procedure CbGrayClick(Sender: TObject);
    procedure BtSaveClick(Sender: TObject);
    procedure FileListBoxClick(Sender: TObject);
    procedure Rd90MouseDown(Sender: TObject; Button: TMouseButton; Shift: TShiftState; X, Y: Integer);
    procedure Rd0MouseDown(Sender: TObject; Button: TMouseButton; Shift: TShiftState; X, Y: Integer);
    procedure Rd180MouseDown(Sender: TObject; Button: TMouseButton; Shift: TShiftState; X, Y: Integer);
    procedure Rd270MouseDown(Sender: TObject; Button: TMouseButton; Shift: TShiftState; X, Y: Integer);
    procedure ImagePaint(Sender: TObject);
    procedure ImageMouseUp(Sender: TObject; Button: TMouseButton; Shift: TShiftState; X, Y: Integer);
    procedure ImageMouseLeave(Sender: TObject);
    procedure EdEraserSizeChange(Sender: TObject);
    procedure BtAboutClick(Sender: TObject);
    procedure BtPrintClick(Sender: TObject);
    procedure CbPrintSelectChange(Sender: TObject);
    procedure BtExitClick(Sender: TObject);
    procedure CbPaperListChange(Sender: TObject);
    procedure SeCopiesChange(Sender: TObject);
    procedure BtLayoutClick(Sender: TObject);
    procedure CbCustomPaperClick(Sender: TObject);
    procedure RdA4Click(Sender: TObject);
    procedure Rd8KClick(Sender: TObject);
    procedure CbLandscapeClick(Sender: TObject);
    procedure EdPaperWidthChange(Sender: TObject);
    procedure EdPaperHeightChange(Sender: TObject);
    procedure TbrSigmaChange(Sender: TObject);
    procedure EtImgNameMouseEnter(Sender: TObject);
    procedure EtImgNameMouseLeave(Sender: TObject);
    procedure TimerFileListTimer(Sender: TObject);
    procedure FileListBoxMouseEnter(Sender: TObject);
    procedure FileListBoxMouseLeave(Sender: TObject);
    procedure FileListBoxMouseMove(Sender: TObject; Shift: TShiftState; X, Y: Integer);
    procedure BtPipetBkClick(Sender: TObject);
    procedure BtPipetWtClick(Sender: TObject);
    procedure CbAutoDeSkewClick(Sender: TObject);
    procedure CbDeEdgeClick(Sender: TObject);
    procedure CbCleanAClick(Sender: TObject);
    procedure BtCutImgClick(Sender: TObject);
    procedure BtEraserClick(Sender: TObject);
    procedure EdAngleKeyPress(Sender: TObject; var Key: Char);
    procedure BtSaveCfgClick(Sender: TObject);
    procedure CbLoadCfgClick(Sender: TObject);
    procedure PanelPaperDblClick(Sender: TObject);
    procedure CbNegativeClick(Sender: TObject);
  private
    FSource: TBitmap;
    FProcessed: TBitmap;
    FUndo: TBitmap;
    FState: TAdjustState;
    FPresetState: TAdjustState;
    FCurrentFile: string;
    FAdjPath: string;
    FIniPath: string;
    FMode: TInteractionMode;
    FDragStart: TPoint;
    FDragLast: TPoint;
    FSelection: TRect;
    FDragging: Boolean;
    FUpdating: Boolean;
    FShowOriginal: Boolean;
    FZoom: Double;
    procedure LoadImage(const FileName: string);
    procedure RebuildProcessed;
    procedure RefreshView;
    procedure UpdateUiFromState;
    procedure UpdateOperation(Op: TOperationKind; Enabled: Boolean);
    procedure SavePreset;
    procedure LoadPreset;
    procedure SaveResult;
    procedure SetInteractionMode(Mode: TInteractionMode);
    function ViewToBitmap(const P: TPoint): TPoint;
    function ActiveBitmap: TBitmap;
    procedure ApplyPickedLevel(const P: TPoint; PickWhite: Boolean);
  public
  end;

var
  FormMain: TFormMain;

implementation

uses
  System.IniFiles, System.IOUtils, System.Math, System.DateUtils,
  Vcl.Imaging.jpeg, Vcl.Imaging.pngimage, Vcl.Printers, About;

{$R *.dfm}

function TFormMain.ActiveBitmap: TBitmap;
begin
  if FShowOriginal then Result := FSource else Result := FProcessed;
end;

procedure TFormMain.UpdateOperation(Op: TOperationKind; Enabled: Boolean);
begin
  if Enabled then AddOperation(FState, Op) else RemoveOperation(FState, Op);
  if not FUpdating and (FSource.Width > 0) then RebuildProcessed;
end;

procedure TFormMain.SetInteractionMode(Mode: TInteractionMode);
begin
  FMode := Mode; FDragging := False; FSelection := Rect(0,0,0,0);
  case Mode of
    imCrop: Screen.Cursor := crCross;
    imEraser: Screen.Cursor := crSizeAll;
    imPickBlack, imPickWhite: Screen.Cursor := crCross;
  else Screen.Cursor := crDefault; end;
  Image.Invalidate;
end;

function TFormMain.ViewToBitmap(const P: TPoint): TPoint;
begin
  if FZoom <= 0 then FZoom := 1;
  Result.X := EnsureRange(Round(P.X/FZoom),0,Max(0,ActiveBitmap.Width-1));
  Result.Y := EnsureRange(Round(P.Y/FZoom),0,Max(0,ActiveBitmap.Height-1));
end;

procedure TFormMain.RefreshView;
var B: TBitmap;
begin
  B := ActiveBitmap;
  if (B=nil) or (B.Width=0) then Exit;
  Image.Width := Max(1,Round(B.Width*FZoom));
  Image.Height := Max(1,Round(B.Height*FZoom));
  PanelPaper.Width := Image.Width; PanelPaper.Height := Image.Height;
  LbWidth.Caption := IntToStr(B.Width); LbHeight.Caption := IntToStr(B.Height);
  Image.Invalidate;
end;

procedure TFormMain.RebuildProcessed;
begin
  if (FSource=nil) or (FSource.Width=0) then Exit;
  ProcessBitmap(FSource,FProcessed,FState);
  FUpdating := True;
  try EdAngle.Text := FormatFloat('0.0',FState.Angle); finally FUpdating := False; end;
  RefreshView;
end;

procedure TFormMain.UpdateUiFromState;
begin
  FUpdating := True;
  try
    CbGray.Checked:=FState.Gray; CbNegative.Checked:=FState.Negative;
    CbAutoDeSkew.Checked:=FState.AutoDeskew; CbDeEdge.Checked:=FState.ExpandEdges;
    CbCleanA.Checked:=FState.CleanA;
    TbrSigma.Position:=FState.Sigma; TbrWt.Position:=FState.TextWeight; TbrBk.Position:=FState.Background;
    LbSigma.Caption:=IntToStr(FState.Sigma); LbWt.Caption:=IntToStr(FState.TextWeight); LbBk.Caption:=IntToStr(FState.Background);
    EdAngle.Text:=FormatFloat('0.0',FState.Angle);
    case ((FState.QuarterTurns mod 4)+4) mod 4 of
      0: Rd0.Checked:=True; 1: Rd90.Checked:=True; 2: Rd180.Checked:=True; 3: Rd270.Checked:=True;
    end;
  finally FUpdating:=False; end;
end;

procedure TFormMain.LoadImage(const FileName: string);
var Pic: TPicture;
begin
  if not FileExists(FileName) then Exit;
  Pic:=TPicture.Create;
  try
    Pic.LoadFromFile(FileName);
    FSource.PixelFormat:=pf24bit; FSource.SetSize(Pic.Width,Pic.Height);
    FSource.Canvas.Brush.Color:=clWhite; FSource.Canvas.FillRect(Rect(0,0,FSource.Width,FSource.Height));
    FSource.Canvas.Draw(0,0,Pic.Graphic); NormalizeBitmap(FSource);
  finally Pic.Free; end;
  FUndo.Assign(FSource); FCurrentFile:=FileName; EtImgName.Text:=ExtractFileName(FileName);
  if CbLoadCfg.Checked then FState:=FPresetState else InitDefaultState(FState);
  UpdateUiFromState; FShowOriginal:=False; FZoom:=1; RebuildProcessed;
end;

procedure TFormMain.SavePreset;
var D:TLegacyAdjData; FS:TFileStream; I,C:Integer; A:Cardinal; W:Word; S:Single;
begin
  FillChar(D,SizeOf(D),0); C:=Min(6,Length(FState.Operations)); Move(C,D[4],4);
  for I:=0 to C-1 do D[8+I]:=Ord(FState.Operations[I]);
  D[$11]:=Ord(FState.Gray); D[$12]:=Ord(FState.Negative);
  for I:=0 to 3 do begin D[$13+I*2]:=FState.Levels[I].HighInput; D[$14+I*2]:=FState.Levels[I].LowInput; end;
  D[$1B]:=Ord(FState.AutoDeskew); S:=FState.Angle; Move(S,D[$1C],4); D[$21]:=Ord(FState.CleanA);
  D[$22]:=FState.Sigma; D[$23]:=FState.TextWeight; D[$24]:=FState.Background;
  W:=Ord(not FState.ExpandEdges); Move(W,D[$2A],2); A:=Cardinal(FState.QuarterTurns); Move(A,D[$2C],4); S:=1.0; Move(S,D[$34],4);
  FS:=TFileStream.Create(FAdjPath,fmCreate); try FS.WriteBuffer(D,SizeOf(D)); finally FS.Free; end;
end;

procedure TFormMain.LoadPreset;
var D:TLegacyAdjData; FS:TFileStream; I,C:Integer; A:Cardinal; W:Word; S:Single;
begin
  InitDefaultState(FPresetState); if not FileExists(FAdjPath) then Exit;
  FS:=TFileStream.Create(FAdjPath,fmOpenRead or fmShareDenyWrite);
  try if FS.Size<SizeOf(D) then Exit; FS.ReadBuffer(D,SizeOf(D)); finally FS.Free; end;
  Move(D[4],C,4); C:=EnsureRange(C,0,6); SetLength(FPresetState.Operations,C);
  for I:=0 to C-1 do if D[8+I]<=Ord(High(TOperationKind)) then FPresetState.Operations[I]:=TOperationKind(D[8+I]);
  FPresetState.Gray:=D[$11]<>0; FPresetState.Negative:=D[$12]<>0;
  for I:=0 to 3 do begin FPresetState.Levels[I].HighInput:=D[$13+I*2]; FPresetState.Levels[I].LowInput:=D[$14+I*2]; end;
  FPresetState.AutoDeskew:=D[$1B]<>0; Move(D[$1C],S,4); FPresetState.Angle:=S; FPresetState.CleanA:=D[$21]<>0;
  FPresetState.Sigma:=D[$22]; FPresetState.TextWeight:=D[$23]; FPresetState.Background:=D[$24];
  Move(D[$2A],W,2); FPresetState.ExpandEdges:=W=0; Move(D[$2C],A,4); FPresetState.QuarterTurns:=Integer(A);
end;

procedure TFormMain.SaveResult;
var J:TJPEGImage; B:TBitmap; N:string;
begin
  if FProcessed.Width=0 then Exit; B:=FProcessed;
  N:=ChangeFileExt(FCurrentFile,'')+'_'+FormatDateTime('yyyymmddhhnnss',Now)+'.jpg';
  J:=TJPEGImage.Create; try J.CompressionQuality:=100; J.Assign(B); J.SaveToFile(N); finally J.Free; end;
  FileListBox.Update;
end;

procedure TFormMain.ApplyPickedLevel(const P:TPoint; PickWhite:Boolean);
var C:TColor; R,G,B,V,Ch:Integer;
begin
  C:=ColorToRGB(FProcessed.Canvas.Pixels[P.X,P.Y]); R:=GetRValue(C); G:=GetGValue(C); B:=GetBValue(C); Ch:=CbLevelChannel.ItemIndex;
  if Ch<0 then Ch:=0; if Ch=0 then V:=Round((R+G+B)/3) else if Ch=1 then V:=R else if Ch=2 then V:=G else V:=B;
  if PickWhite then FState.Levels[Ch].HighInput:=EnsureRange(V,1,255) else FState.Levels[Ch].LowInput:=EnsureRange(V,0,254);
  AddOperation(FState,opLevels); RebuildProcessed; SetInteractionMode(imNone);
end;

procedure TFormMain.FormCreate(Sender:TObject);
var Ini:TIniFile; I:Integer;
begin
  FSource:=TBitmap.Create; FProcessed:=TBitmap.Create; FUndo:=TBitmap.Create; FZoom:=1; FMode:=imNone;
  FAdjPath:=ChangeFileExt(Application.ExeName,'.adj'); FIniPath:=ChangeFileExt(Application.ExeName,'.ini');
  InitDefaultState(FState); InitDefaultState(FPresetState); LoadPreset;
  Ini:=TIniFile.Create(FIniPath);
  try
    Left:=Ini.ReadInteger('Window','Left',Left); Top:=Ini.ReadInteger('Window','Top',Top); Width:=Ini.ReadInteger('Window','Width',Width); Height:=Ini.ReadInteger('Window','Height',Height);
    FileListBox.Directory:=Ini.ReadString('Picture','Folder',ExtractFilePath(Application.ExeName));
  finally Ini.Free; end;
  CbPrintSelect.Items.Assign(Printer.Printers); if Printer.PrinterIndex>=0 then CbPrintSelect.ItemIndex:=Printer.PrinterIndex;
  CbPaperList.Items.Text:='A4'#13#10'A3'#13#10'B4'#13#10'B3'#13#10'8K'#13#10'16K'#13#10'32K'; CbPaperList.ItemIndex:=0;
  for I:=0 to FileListBox.Items.Count-1 do if FileExists(FileListBox.Directory+'\'+FileListBox.Items[I]) then Break;
  FileListBox.Height:=0; UpdateUiFromState;
end;

procedure TFormMain.FormClose(Sender:TObject;var Action:TCloseAction);
var Ini:TIniFile;
begin
  Ini:=TIniFile.Create(FIniPath); try Ini.WriteInteger('Window','Left',Left); Ini.WriteInteger('Window','Top',Top); Ini.WriteInteger('Window','Width',Width); Ini.WriteInteger('Window','Height',Height); Ini.WriteString('Picture','Folder',FileListBox.Directory); Ini.WriteString('Picture','version','0.8.2'); finally Ini.Free; end;
  FUndo.Free; FProcessed.Free; FSource.Free; Action:=caFree;
end;

procedure TFormMain.BtOpenDirClick(Sender:TObject);
begin
  if OdOpenFIle.Execute then begin FileListBox.Directory:=ExtractFilePath(OdOpenFIle.FileName); LoadImage(OdOpenFIle.FileName); end;
end;

procedure TFormMain.FileListBoxClick(Sender:TObject);
begin if FileExists(FileListBox.FileName) then LoadImage(FileListBox.FileName); end;
procedure TFormMain.BtSaveClick(Sender:TObject); begin SaveResult; end;
procedure TFormMain.BtDispOriClick(Sender:TObject); begin FShowOriginal:=not FShowOriginal; RefreshView; end;
procedure TFormMain.BtExitClick(Sender:TObject); begin Close; end;
procedure TFormMain.BtAboutClick(Sender:TObject); begin FormAbout.ShowModal; end;

procedure TFormMain.CbGrayClick(Sender:TObject);
begin if FUpdating then Exit; FState.Gray:=CbGray.Checked; UpdateOperation(opGray,FState.Gray); end;
procedure TFormMain.CbNegativeClick(Sender:TObject);
begin if FUpdating then Exit; FState.Negative:=CbNegative.Checked; UpdateOperation(opNegative,FState.Negative); end;
procedure TFormMain.CbCleanAClick(Sender:TObject);
begin if FUpdating then Exit; FState.CleanA:=CbCleanA.Checked; UpdateOperation(opBleach,FState.CleanA); end;
procedure TFormMain.CbAutoDeSkewClick(Sender:TObject);
begin if FUpdating then Exit; FState.AutoDeskew:=CbAutoDeSkew.Checked; UpdateOperation(opDeskew,FState.AutoDeskew or (Abs(FState.Angle)>0.001)); end;
procedure TFormMain.CbDeEdgeClick(Sender:TObject);
begin if FUpdating then Exit; FState.ExpandEdges:=CbDeEdge.Checked; if HasOperation(FState,opDeskew) then RebuildProcessed; end;

procedure TFormMain.TbrSigmaChange(Sender:TObject);
begin if FUpdating then Exit; FState.Sigma:=TbrSigma.Position; LbSigma.Caption:=IntToStr(FState.Sigma); AddOperation(FState,opBleach); RebuildProcessed; end;
procedure TFormMain.TbrWtChange(Sender:TObject);
begin if FUpdating then Exit; FState.TextWeight:=TbrWt.Position; FState.Background:=TbrBk.Position; LbWt.Caption:=IntToStr(FState.TextWeight); LbBk.Caption:=IntToStr(FState.Background); AddOperation(FState,opBleach); RebuildProcessed; end;
procedure TFormMain.CbDefAdjClick(Sender:TObject);
begin if FUpdating then Exit; if CbDefAdj.Checked then begin TbrSigma.Position:=50; TbrWt.Position:=20; TbrBk.Position:=40; end; end;

procedure TFormMain.Rd0MouseDown(Sender:TObject;Button:TMouseButton;Shift:TShiftState;X,Y:Integer); begin if not FUpdating then begin FState.QuarterTurns:=0; AddOperation(FState,opQuarterRotate); RebuildProcessed; end; end;
procedure TFormMain.Rd90MouseDown(Sender:TObject;Button:TMouseButton;Shift:TShiftState;X,Y:Integer); begin if not FUpdating then begin FState.QuarterTurns:=1; AddOperation(FState,opQuarterRotate); RebuildProcessed; end; end;
procedure TFormMain.Rd180MouseDown(Sender:TObject;Button:TMouseButton;Shift:TShiftState;X,Y:Integer); begin if not FUpdating then begin FState.QuarterTurns:=2; AddOperation(FState,opQuarterRotate); RebuildProcessed; end; end;
procedure TFormMain.Rd270MouseDown(Sender:TObject;Button:TMouseButton;Shift:TShiftState;X,Y:Integer); begin if not FUpdating then begin FState.QuarterTurns:=3; AddOperation(FState,opQuarterRotate); RebuildProcessed; end; end;

procedure TFormMain.EdAngleKeyPress(Sender:TObject;var Key:Char);
var V:Double;
begin
  if Key in [#13,' '] then begin Key:=#0; if TryStrToFloat(EdAngle.Text,V) and (V>-90) and (V<90) then begin FState.Angle:=V; FState.AutoDeskew:=False; CbAutoDeSkew.Checked:=False; UpdateOperation(opDeskew,Abs(V)>0.001); end else EdAngle.Text:=FormatFloat('0.0',FState.Angle); end
  else if not (Key in ['0'..'9','-','.',#8,#127]) then Key:=#0;
end;

procedure TFormMain.BtPipetBkClick(Sender:TObject); begin SetInteractionMode(imPickBlack); end;
procedure TFormMain.BtPipetWtClick(Sender:TObject); begin SetInteractionMode(imPickWhite); end;
procedure TFormMain.BtCutImgClick(Sender:TObject); begin FUndo.Assign(FSource); SetInteractionMode(imCrop); end;
procedure TFormMain.BtEraserClick(Sender:TObject); begin if FMode=imEraser then SetInteractionMode(imNone) else begin FUndo.Assign(FProcessed); SetInteractionMode(imEraser); end; end;
procedure TFormMain.EdEraserSizeChange(Sender:TObject); begin end;

procedure TFormMain.ImageMouseDown(Sender:TObject;Button:TMouseButton;Shift:TShiftState;X,Y:Integer);
var P:TPoint;
begin
  if Button<>mbLeft then Exit; P:=ViewToBitmap(Point(X,Y));
  case FMode of
    imPickBlack: ApplyPickedLevel(P,False); imPickWhite: ApplyPickedLevel(P,True);
    imCrop: begin FDragging:=True; FDragStart:=P; FDragLast:=P; FSelection:=Rect(P.X,P.Y,P.X,P.Y); end;
    imEraser: begin FDragging:=True; EraseBitmap(FProcessed,P,EdEraserSize.Value); Image.Invalidate; end;
  end;
end;

procedure TFormMain.ImageMouseMove(Sender:TObject;Shift:TShiftState;X,Y:Integer);
var P:TPoint;
begin
  P:=ViewToBitmap(Point(X,Y)); LbX.Caption:=IntToStr(P.X); LbY.Caption:=IntToStr(P.Y);
  if not FDragging then Exit; FDragLast:=P;
  if FMode=imCrop then begin FSelection:=Rect(Min(FDragStart.X,P.X),Min(FDragStart.Y,P.Y),Max(FDragStart.X,P.X)+1,Max(FDragStart.Y,P.Y)+1); Image.Invalidate; end
  else if FMode=imEraser then begin EraseBitmap(FProcessed,P,EdEraserSize.Value); Image.Invalidate; end;
end;

procedure TFormMain.ImageMouseUp(Sender:TObject;Button:TMouseButton;Shift:TShiftState;X,Y:Integer);
var B:TBitmap;
begin
  if not FDragging then Exit; FDragging:=False;
  if (FMode=imCrop) and (FSelection.Width>1) and (FSelection.Height>1) then begin B:=TBitmap.Create; try CropBitmap(FProcessed,FSelection,B); FSource.Assign(B); SetLength(FState.Operations,0); FState.Angle:=0; FState.QuarterTurns:=0; RebuildProcessed; finally B.Free; end; SetInteractionMode(imNone); end;
end;

procedure TFormMain.ImageMouseLeave(Sender:TObject); begin LbX.Caption:='-'; LbY.Caption:='-'; end;
procedure TFormMain.ImagePaint(Sender:TObject);
var B:TBitmap; R:TRect;
begin
  B:=ActiveBitmap; Image.Canvas.Brush.Color:=clWhite; Image.Canvas.FillRect(Image.ClientRect); if (B=nil) or (B.Width=0) then Exit;
  R:=Rect(0,0,Image.Width,Image.Height); Image.Canvas.StretchDraw(R,B);
  if (FMode=imCrop) and not IsRectEmpty(FSelection) then begin Image.Canvas.Brush.Style:=bsClear; Image.Canvas.Pen.Color:=clRed; Image.Canvas.Pen.Style:=psDash; R:=Rect(Round(FSelection.Left*FZoom),Round(FSelection.Top*FZoom),Round(FSelection.Right*FZoom),Round(FSelection.Bottom*FZoom)); Image.Canvas.Rectangle(R); Image.Canvas.Brush.Style:=bsSolid; end;
end;

procedure TFormMain.FormKeyDown(Sender:TObject;var Key:Word;Shift:TShiftState);
begin
  if (ssCtrl in Shift) and (Key=Ord('Z')) and (FUndo.Width>0) then begin FSource.Assign(FUndo); InitDefaultState(FState); UpdateUiFromState; RebuildProcessed; Key:=0; end
  else if Key=VK_ESCAPE then begin SetInteractionMode(imNone); Key:=0; end;
end;

procedure TFormMain.FormMouseWheelUp(Sender:TObject;Shift:TShiftState;MousePos:TPoint;var Handled:Boolean); begin FZoom:=Min(8,FZoom*1.1); RefreshView; Handled:=True; end;
procedure TFormMain.FormMouseWheelDown(Sender:TObject;Shift:TShiftState;MousePos:TPoint;var Handled:Boolean); begin FZoom:=Max(0.05,FZoom/1.1); RefreshView; Handled:=True; end;
procedure TFormMain.PanelPaperDblClick(Sender:TObject); begin BtLayoutClick(Sender); end;
procedure TFormMain.BtLayoutClick(Sender:TObject); begin if (FProcessed.Width>0) and (PanelImg.ClientWidth>20) and (PanelImg.ClientHeight>20) then begin FZoom:=Min((PanelImg.ClientWidth-20)/FProcessed.Width,(PanelImg.ClientHeight-20)/FProcessed.Height); RefreshView; end; end;
procedure TFormMain.FormResize(Sender:TObject); begin if FSource.Width>0 then Image.Invalidate; end;
procedure TFormMain.FormMouseEnter(Sender:TObject); begin Screen.Cursor:=crDefault; end;

procedure TFormMain.BtSaveCfgClick(Sender:TObject); begin FPresetState:=FState; SavePreset; end;
procedure TFormMain.CbLoadCfgClick(Sender:TObject); begin if CbLoadCfg.Checked then begin LoadPreset; FState:=FPresetState; end else InitDefaultState(FState); UpdateUiFromState; if FSource.Width>0 then RebuildProcessed; end;

procedure TFormMain.CbPrintSelectChange(Sender:TObject); begin if CbPrintSelect.ItemIndex>=0 then Printer.PrinterIndex:=CbPrintSelect.ItemIndex; end;
procedure TFormMain.SeCopiesChange(Sender:TObject); begin if SeCopies.Value<1 then SeCopies.Value:=1; end;
procedure TFormMain.BtPrintClick(Sender:TObject);
var R:TRect; S:Double; W,H:Integer;
begin
  if FProcessed.Width=0 then Exit; Printer.Copies:=SeCopies.Value; Printer.BeginDoc; try S:=Min(Printer.PageWidth/FProcessed.Width,Printer.PageHeight/FProcessed.Height); W:=Round(FProcessed.Width*S); H:=Round(FProcessed.Height*S); R:=Rect((Printer.PageWidth-W) div 2,(Printer.PageHeight-H) div 2,(Printer.PageWidth+W) div 2,(Printer.PageHeight+H) div 2); Printer.Canvas.StretchDraw(R,FProcessed); finally Printer.EndDoc; end;
end;

procedure TFormMain.CbCustomPaperClick(Sender:TObject); begin EdPaperWidth.Enabled:=CbCustomPaper.Checked; EdPaperHeight.Enabled:=CbCustomPaper.Checked; end;
procedure TFormMain.RdA4Click(Sender:TObject); begin if not FUpdating then begin CbPaperList.ItemIndex:=0; EdPaperWidth.Text:='210'; EdPaperHeight.Text:='297'; end; end;
procedure TFormMain.Rd8KClick(Sender:TObject); begin if not FUpdating then begin CbPaperList.ItemIndex:=4; EdPaperWidth.Text:='270'; EdPaperHeight.Text:='390'; end; end;
procedure TFormMain.CbLandscapeClick(Sender:TObject); var S:string; begin S:=EdPaperWidth.Text; EdPaperWidth.Text:=EdPaperHeight.Text; EdPaperHeight.Text:=S; end;
procedure TFormMain.CbPaperListChange(Sender:TObject); begin if CbPaperList.ItemIndex<4 then RdA4.Checked:=True else Rd8K.Checked:=True; end;
procedure TFormMain.EdPaperWidthChange(Sender:TObject); begin end;
procedure TFormMain.EdPaperHeightChange(Sender:TObject); begin end;

procedure TFormMain.EtImgNameMouseEnter(Sender:TObject); begin FileListBox.Height:=Min(240,Max(80,FileListBox.Items.Count*FileListBox.ItemHeight+4)); TimerFileList.Enabled:=True; end;
procedure TFormMain.EtImgNameMouseLeave(Sender:TObject); begin TimerFileList.Enabled:=True; end;
procedure TFormMain.TimerFileListTimer(Sender:TObject); begin FileListBox.Height:=0; TimerFileList.Enabled:=False; end;
procedure TFormMain.FileListBoxMouseEnter(Sender:TObject); begin TimerFileList.Enabled:=False; end;
procedure TFormMain.FileListBoxMouseLeave(Sender:TObject); begin TimerFileList.Enabled:=True; end;
procedure TFormMain.FileListBoxMouseMove(Sender:TObject;Shift:TShiftState;X,Y:Integer); begin end;

end.
